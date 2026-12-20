#!/usr/bin/env python3
"""Builds the basis pack `basis-<version>.sqlite` (PLAN 5.7 steps 1–5, PLAN-WEB 4.4/4.5, B3).

Input: the official BLS 4.0 file (downloaded on the runner, sha256 pinned in
`food-data/basis/bls/SOURCE.md`), the errata (`food-data/basis/errata/`), the curated Austrian layer
(`food-data/basis/curated/`), `food-data/shared/heads.txt` and the golden set
`food-data/shared/golden-search.tsv`. Output: exactly the schema `food-data/schema/basis.sql`
(contract 1.0), plain SQLite, `page_size 4096`, `journal_mode DELETE`, rows in key order, VACUUM;
the same inputs and FOOD_* values give a byte-identical file.

Steps
1. BLS: download + sha256 (bls_source), header assertions and strict cell parsing (bls_reader).
2. Errata 08/2026 (errata.py): kcal −= 2·OLSAC, kJ −= 8·OLSAC (411 foods), anchovy values dropped
   (→ excluded: no energy), TR → 0, -, <LOD, <LOQ → NULL. Atwater plausibility ≥ 95 % or stop.
3. Curated layer (curated.py): lint, then every code checked against the BLS.
4. Dishes (dishes.py) from BLS ingredients.
5. Foods: short names and ranks, aliases (+ „TK“ for frozen foods), liquids per 100 ml with density,
   micronutrients as `micro_json` (keys of the app's MICRO_KEYS), search_text (searchtext.py).
6. Checks before writing: budget ≤ 4 MB, gate-5 smoke queries, golden recall@300 of the basis part
   ≥ 97 %, every golden basis id exists; REPORT.md section and an inspection folder.

Builder interface (food-data.yml): `--out dist/`; FOOD_BUILT_AT, FOOD_RELEASE_URL, FOOD_PIPELINE_REPO,
FOOD_PIPELINE_COMMIT, FOOD_RELEASE_TAG from the environment. The version comes from
`food-data/basis/VERSION`; a published version is immutable (manifest.py refuses other bytes under
the same version), so every change of BLS, errata, curation or builder needs a new version.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from basis import bls_reader, bls_source, curated as curated_mod, dishes as dishes_mod, errata as errata_mod  # noqa: E402
from basis import golden as golden_mod, inspect_log, searchtext  # noqa: E402

FOOD_DATA = HERE.parents[1]
SCHEMA_DIR = FOOD_DATA / "schema"
BASIS_DIR = FOOD_DATA / "basis"
SHARED_DIR = FOOD_DATA / "shared"

BUDGET_BYTES = 4_000_000
GOLDEN_MIN_RECALL = 0.97
SMOKE_QUERIES = ["semmel", "paradeiser", "topfen", "erdäpfel", "käse"]
LICENCE_URL = "https://creativecommons.org/licenses/by/4.0/"
ATTRIBUTION_DE = (
    "Nährwerte: Bundeslebensmittelschlüssel (BLS) 4.0, © Max Rubner-Institut, CC BY 4.0 – verändert "
    "(Auswahl, Kurznamen, österreichische Bezeichnungen, Portionen)"
)
EG_ATTRIBUTION_DE = (
    "Kurznamen, österreichische Bezeichnungen, Synonyme, Portionsgrößen (EatGood-Schätzung) und berechnete "
    "Gerichte: TrainHard (EatGood), CC BY 4.0"
)
SOURCES = [
    {
        "id": "bls",
        "name": "Bundeslebensmittelschlüssel (BLS) 4.0 – Deutsche Nährstoffdatenbank, Max Rubner-Institut",
        "version": "4.0 (2025)",
        "licence": "CC-BY-4.0",
        "licence_url": LICENCE_URL,
        "attribution_de": ATTRIBUTION_DE,
        "changes_de": (
            "Errata 08/2026 angewendet (Energie ohne doppelt gezählte Oligosaccharide, unvollständige Sardellen-Werte "
            "entfernt); Getränke je 100 ml umgerechnet; Kurznamen, österreichische Bezeichnungen, Portionen ergänzt"
        ),
    },
    {
        "id": "eg",
        "name": "EatGood-Kuratierung (TrainHard)",
        "version": None,
        "licence": "CC-BY-4.0",
        "licence_url": LICENCE_URL,
        "attribution_de": EG_ATTRIBUTION_DE,
        "changes_de": "eigene Arbeit; Gerichte aus BLS-Zutaten berechnet (Rezepte in food-data/basis/curated/dishes/)",
    },
]
STATE_WORDS = [
    "frittiert", "gebacken", "gebraten", "gegrillt", "geschmort", "gedünstet", "druckgedämpft", "gedämpft", "pochiert",
    "gargezogen", "gekocht", "getoastet", "geröstet", "überbacken", "gratiniert", "getrocknet", "tiefgefroren", "roh",
]
NUTRIENT_COLUMNS = [
    ("kcal", "ENERCC", 1), ("fat", "FAT", 2), ("sat_fat", "FASAT", 2), ("carbs", "CHO", 2), ("sugars", "SUGAR", 2),
    ("fiber", "FIBT", 2), ("protein", "PROT625", 2), ("salt", "NACL", 3), ("alcohol", "ALC", 2),
]


class BuildError(RuntimeError):
    pass


@dataclass
class FoodRow:
    id: str
    name: str
    name_long: str | None
    grp: str
    state: str | None
    basis: int
    density: float | None
    nutrients: dict[str, float | None]
    micro_json: str | None
    rank: int
    source_id: str
    search_text: str = ""
    order: tuple = ()


@dataclass
class PackData:
    foods: list[FoodRow]
    aliases: list[tuple[str, str, str, str]]          # food_id, alias, alias_norm, region
    synonyms: list[tuple[int, str, str]]              # grp, term_norm, region
    term_boost: list[tuple[str, str, float]]
    portions: list[tuple[str, str, str, float, int, str]]
    unit_defaults: list[tuple[str, str, float, str]]
    dish_components: list[tuple[str, str, float]]
    stats: dict = field(default_factory=dict)


def sig(x: float | None, digits: int = 3) -> float | None:
    """x rounded to `digits` significant digits (micronutrients)."""
    if x is None:
        return None
    if x == 0:
        return 0.0
    from math import floor, log10

    return round(x, -int(floor(log10(abs(x)))) + digits - 1)


def state_of(name: str) -> str | None:
    low = name.lower()
    for w in STATE_WORDS:
        if re.search(rf"(?<![a-zäöüß]){w}(?![a-zäöüß])", low):
            return w
    if re.search(r"\bkonserve\b", low):
        return "Konserve"
    return None


def micro_json(values: dict[str, float | None], factor: float = 1.0) -> str | None:
    m = {}
    for key, comp in bls_reader.MICRO.items():
        v = values.get(comp)
        if v is not None:
            m[key] = sig(v * factor)
    return json.dumps(m, separators=(",", ":"), sort_keys=True) if m else None


def nutrients_of(values: dict[str, float | None], factor: float = 1.0) -> dict[str, float | None]:
    out = {}
    for col, comp, nd in NUTRIENT_COLUMNS:
        v = values.get(comp)
        out[col] = None if v is None else round(v * factor, nd)
    return out


def liquid_density(code: str, name: str, rules: list[dict]) -> float | None:
    subject = f"{code} {name}"
    for r in rules:
        if re.search(r["pattern"], subject):
            return float(r["density"])
    return None


def assemble(foods: list[bls_reader.BlsFood], cur: curated_mod.Curated, heads: list[str]) -> PackData:
    """All rows of the pack (pure; no I/O)."""
    by_code = {f.code: f for f in foods if f.values.get("ENERCC") is not None}
    display = {r["id"]: r for r in cur.display_names}
    alias_rows: dict[str, list[tuple[str, str]]] = {}
    for r in cur.aliases:
        alias_rows.setdefault(r["id"], []).append((r["alias"], r["region"]))
    for dish in cur.dishes:   # aliases from the dish file count for every region
        have = {searchtext.norm(a) for a, _ in alias_rows.get(dish.id, [])}
        for a in dish.aliases:
            if searchtext.norm(a) not in have:
                alias_rows.setdefault(dish.id, []).append((a, "ALL"))
                have.add(searchtext.norm(a))
    rows: list[FoodRow] = []
    tk_aliases: list[str] = []
    for code, f in by_code.items():
        d = display.get(code)
        name = d["name"] if d else f.name
        density = liquid_density(code, f.name, cur.liquids)
        factor = density if density else 1.0
        if "tiefgefroren" in f.name.lower():
            tk_aliases.append(code)
        rows.append(FoodRow(
            id=code, name=name, name_long=f.name if d and d["name"] != f.name else None, grp=code[0],
            state=state_of(f.name), basis=1 if density else 0, density=density,
            nutrients=nutrients_of(f.values, factor), micro_json=micro_json(f.values, factor),
            rank=int(d["rank"]) if d else 0, source_id="bls",
            order=(0 if code[5:7] == "00" else 1, code),
        ))
        extra = d["terms"].split() if d else []
        parts = [name] + ([f.name] if d and d["name"] != f.name else []) + [a for a, _ in alias_rows.get(code, [])]
        parts += (["TK"] if code in tk_aliases else []) + extra
        rows[-1].search_text = searchtext.compose(parts, heads)
    values_by_code = {c: f.values for c, f in by_code.items()}
    dish_components: list[tuple[str, str, float]] = []
    portions: list[tuple[str, str, str, float, int, str]] = []
    for dish in cur.dishes:
        dv = dishes_mod.compute(dish, values_by_code, list(bls_reader.MICRO.values()))
        rows.append(FoodRow(
            id=dish.id, name=dish.name, name_long=None, grp=dish.grp, state=None, basis=0, density=None,
            nutrients=nutrients_of(dv.values), micro_json=micro_json(dv.values), rank=dish.rank, source_id="eg",
            order=(2, dish.id),
        ))
        rows[-1].search_text = searchtext.compose([dish.name] + [a for a, _ in alias_rows.get(dish.id, [])] + dish.terms, heads)
        for code, g in dv.components:
            dish_components.append((dish.id, code, round(g, 2)))
        portions.append((dish.id, "portion", f"{dish.portion_label} ({dish.portion_g:g} g)", dish.portion_g, 1, "eg"))
    rows.sort(key=lambda r: r.order)
    aliases: list[tuple[str, str, str, str]] = []
    for fid in sorted(alias_rows):
        for a, region in alias_rows[fid]:
            aliases.append((fid, a, searchtext.norm(a), region))
    for code in sorted(tk_aliases):
        if not any(norm_a == "tk" for fid, _, norm_a, _ in aliases if fid == code):
            aliases.append((code, "TK", "tk", "ALL"))
    aliases.sort(key=lambda a: (a[0], a[2], a[1]))
    region_of: dict[tuple[int, str], str] = {}
    for r in cur.synonyms:
        region_of.setdefault((int(r["group"]), searchtext.norm(r["term"])), r["region"])
    synonyms = sorted((g, t, region_of[(g, t)]) for (g, t) in region_of)
    term_boost = sorted({(r["term"], r["code_prefix"], float(r["boost"])) for r in cur.term_boost})
    for r in cur.portions:
        portions.append((r["id"], r["key"], r["label"], float(r["qty"]), int(r["default"]), r["source"]))
    portions.sort(key=lambda p: (p[0], p[1]))
    unit_defaults = sorted((r["code_prefix"], r["label"], float(r["qty"]), r["source"]) for r in cur.unit_defaults)
    dish_components.sort()
    return PackData(rows, aliases, synonyms, term_boost, portions, unit_defaults, dish_components)


def write_pack(path: Path, data: PackData, meta: dict[str, str]) -> None:
    ddl = (SCHEMA_DIR / "basis.sql").read_text(encoding="utf-8")
    for p in (path, path.with_name(path.name + "-journal")):
        p.unlink(missing_ok=True)
    con = sqlite3.connect(path, isolation_level=None)
    try:
        con.execute("PRAGMA page_size = 4096")
        con.execute("PRAGMA journal_mode = DELETE")
        con.executescript(ddl)
        con.execute("BEGIN")
        for s in SOURCES:
            con.execute(
                "INSERT INTO source (id, name, version, licence, licence_url, attribution_de, changes_de) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (s["id"], s["name"], s["version"], s["licence"], s["licence_url"], s["attribution_de"], s["changes_de"]),
            )
        for rowid, f in enumerate(data.foods, start=1):
            n = f.nutrients
            con.execute(
                "INSERT INTO food (rowid, id, name, name_long, grp, state, basis, density, kcal, fat, sat_fat, carbs, sugars, fiber,"
                " protein, salt, alcohol, micro_json, rank, source_id, search_text) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (rowid, f.id, f.name, f.name_long, f.grp, f.state, f.basis, f.density, n["kcal"], n["fat"], n["sat_fat"], n["carbs"],
                 n["sugars"], n["fiber"], n["protein"], n["salt"], n["alcohol"], f.micro_json, f.rank, f.source_id, f.search_text),
            )
        con.executemany("INSERT INTO alias (food_id, alias, alias_norm, region) VALUES (?, ?, ?, ?)", data.aliases)
        con.executemany("INSERT INTO synonym (grp, term_norm, region) VALUES (?, ?, ?)", data.synonyms)
        con.executemany("INSERT INTO term_boost (term_norm, code_prefix, boost) VALUES (?, ?, ?)", data.term_boost)
        con.executemany("INSERT INTO portion (food_id, key, label, qty, is_default, source_id) VALUES (?, ?, ?, ?, ?, ?)", data.portions)
        con.executemany("INSERT INTO unit_default (code_prefix, label, qty, source_id) VALUES (?, ?, ?, ?)", data.unit_defaults)
        con.executemany("INSERT INTO dish_component (dish_id, food_id, grams) VALUES (?, ?, ?)", data.dish_components)
        for k in sorted(meta):
            con.execute("INSERT INTO meta (key, value) VALUES (?, ?)", (k, meta[k]))
        con.execute("COMMIT")
        con.execute("VACUUM")
        mode = con.execute("PRAGMA journal_mode").fetchone()[0]
        if str(mode).lower() != "delete":
            raise BuildError(f"journal_mode {mode}")
        if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise BuildError("integrity_check")
    finally:
        con.close()


def pack_search_rows(path: Path) -> tuple[list[str], list[str], list[int], dict[int, list[str]]]:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        rows = con.execute("SELECT id, search_text, rank FROM food ORDER BY rowid").fetchall()
        groups: dict[int, list[str]] = {}
        for g, t in con.execute("SELECT grp, term_norm FROM synonym ORDER BY grp, term_norm"):
            groups.setdefault(g, []).append(t)
    finally:
        con.close()
    return [r[0] for r in rows], [r[1] for r in rows], [r[2] for r in rows], groups


def search(texts: list[str], prior: list[int], synonyms, q: str) -> list[int]:
    variants = searchtext.query_variants(q, synonyms)
    hits = [i for i, t in enumerate(texts) if searchtext.matches_query(t, variants)]
    return golden_mod.top_by_prior(hits, prior)


def read_version() -> str:
    v = (BASIS_DIR / "VERSION").read_text(encoding="utf-8").strip()
    if not re.match(r"^\d+\.\d+\.\d+$", v):
        raise BuildError(f"basis/VERSION {v!r} ist keine Version x.y.z")
    return v


def env(name: str, default: str | None = None) -> str:
    v = os.environ.get(name, default)
    if not v:
        raise BuildError(f"Umgebungsvariable {name} fehlt (Builder-Schnittstelle von food-data.yml)")
    return v


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True, help="Zielordner (dist/)")
    ap.add_argument("--work", default=os.environ.get("RUNNER_TEMP", "work") + "/basis", help="Arbeitsordner (Download)")
    ap.add_argument("--inspect", help="Ordner für Prüfdateien (Bericht, Stichprobe, Kopie des Pakets)")
    ap.add_argument("--print-inspect", action="store_true", help="Prüfordner als base64-Archiv ins Log schreiben")
    ap.add_argument("--report-dir", help="Ordner für REPORT-part.md (gates.py hängt ihn an dist/REPORT.md an); ohne: Abschnitt in <out>/REPORT.md")
    ap.add_argument("--dev-xlsx", help="NUR ENTWICKLUNG: lokale BLS-xlsx statt Download (ohne sha256-Prüfung, nie veröffentlichen)")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    version = read_version()
    built_at = env("FOOD_BUILT_AT")
    release_url = env("FOOD_RELEASE_URL")
    pipeline_repo = env("FOOD_PIPELINE_REPO")
    pipeline_commit = env("FOOD_PIPELINE_COMMIT")
    report: list[str] = []

    # 1. BLS
    sha = bls_source.pinned_sha256(BASIS_DIR / "bls" / "SOURCE.md")
    if a.dev_xlsx:
        print("::warning::Entwicklungsbuild aus lokaler xlsx – nicht veröffentlichen")
        data_xlsx, snapshot, download_url, licence_text = Path(a.dev_xlsx).read_bytes(), "dev-unverified", "file", ""
    else:
        files = bls_source.fetch(Path(a.work), sha)
        data_xlsx, snapshot, download_url, licence_text = files.data_xlsx, files.zip_sha256, files.download_url, files.page_licence_text
    foods = bls_reader.read_workbook(data_xlsx)
    bls_reader.check_row_count(foods)
    markers: dict[str, int] = {}
    for f in foods:
        for m in f.markers.values():
            markers[m] = markers.get(m, 0) + 1

    # 2. errata + Atwater
    errata = errata_mod.load(BASIS_DIR / "errata" / "bls40-2026-08.toml")
    er = errata_mod.apply(foods, errata, None if a.dev_xlsx else snapshot)
    share, bad = errata_mod.atwater_share(foods)
    if share < errata_mod.ATWATER_MIN_SHARE:
        raise BuildError(f"Atwater-Plausibilität {share:.1%} < {errata_mod.ATWATER_MIN_SHARE:.0%} – Spalten falsch gelesen?")

    # 3. curated layer
    cur = curated_mod.load(BASIS_DIR / "curated")
    if cur.problems:
        raise BuildError("Kuratierte Dateien fehlerhaft:\n  " + "\n  ".join(cur.problems))
    with_energy = {f.code for f in foods if f.values.get("ENERCC") is not None}
    problems = curated_mod.check_against_bls(cur, with_energy, {f.code for f in foods})
    if problems:
        raise BuildError("Kuratierung passt nicht zum BLS:\n  " + "\n  ".join(problems))
    heads = searchtext.load_heads(SHARED_DIR / "heads.txt")

    # 4./5. rows
    data = assemble(foods, cur, heads)
    meta = {
        "schema_version": "1.0",
        "pack_id": "basis",
        "data_version": version,
        "built_at": built_at,
        "licence": "CC-BY-4.0",
        "licence_url": LICENCE_URL,
        "contents_licence": "CC-BY-4.0",
        "attribution_de": ATTRIBUTION_DE,
        "source": "Bundeslebensmittelschlüssel (BLS) 4.0, Max Rubner-Institut; eigene Ergänzungen (EatGood)",
        "source_url": "https://blsdb.de",
        "source_doi": "https://doi.org/10.25826/Data20251217-134202-0",
        "source_snapshot": snapshot,
        "errata": errata["id"],
        "release_url": release_url,
        "pipeline_repo": pipeline_repo,
        "pipeline_commit": pipeline_commit,
        "rows": str(len(data.foods)),
        "search_rule": "substr-v1",
        "pack_kind": "release",
    }
    path = out / f"basis-{version}.sqlite"
    write_pack(path, data, meta)
    size = path.stat().st_size
    sha_pack = hashlib.sha256(path.read_bytes()).hexdigest()

    # 6. checks on the written pack (as the app reads it)
    ids, texts, prior, groups = pack_search_rows(path)
    syn = searchtext.build_synonym_index(list(groups.values()))
    smoke = {q: len(search(texts, prior, syn, q)) for q in SMOKE_QUERIES}
    rows_g, gproblems, freeze = golden_mod.parse(SHARED_DIR / "golden-search.tsv")
    if gproblems:
        raise BuildError("golden-search.tsv fehlerhaft: " + "; ".join(gproblems[:10]))
    rec = golden_mod.basis_recall(rows_g, ids, texts, prior, syn, searchtext.query_variants, searchtext.matches_query)
    unknown = sorted({u for r in rec["results"] for u in r["unknown"]})
    failures: list[str] = []
    if size > BUDGET_BYTES:
        failures.append(f"Paket {size} Bytes > Budget {BUDGET_BYTES}")
    failures += [f"Smoke „{q}“: kein Treffer" for q, n in smoke.items() if n == 0]
    if unknown:
        failures.append(f"Golden-Set erwartet unbekannte Basis-IDs: {unknown}")
    if rec["recall"] < GOLDEN_MIN_RECALL:
        failures.append(f"Golden recall@300 (Basis) {rec['recall']:.1%} < {GOLDEN_MIN_RECALL:.0%}")

    n_curated = sum(1 for f in data.foods if f.rank > 0)
    n_liquid = sum(1 for f in data.foods if f.basis == 1)
    with_micro = sum(1 for f in data.foods if f.micro_json)
    missed = [r for r in rec["results"] if not r["found"]]
    report += [
        f"## Basis-Paket {version}",
        "",
        f"- Datei `{path.name}`: {size:,} Bytes (Budget {BUDGET_BYTES:,}), sha256 `{sha_pack}`",
        f"- Quelle: BLS 4.0 `{bls_source.ZIP_NAME}` sha256 `{snapshot}` ({download_url}); Suchregel {searchtext.IMPLEMENTATION}",
        f"- Lebensmittel: {len(data.foods)} = {len(foods) - len(er.excluded)} aus dem BLS + {len(cur.dishes)} berechnete Gerichte"
        f" · {n_curated} mit Kurzname/Rang · {n_liquid} je 100 ml · {with_micro} mit Mikronährstoffen",
        f"- Errata {errata['id']}: Energie korrigiert bei {er.olsac_corrected} Lebensmitteln (OLSAC); ohne Energie ausgeschlossen: "
        f"{', '.join(er.excluded) or '–'}; Zellmarker {json.dumps(markers, ensure_ascii=False, sort_keys=True)}",
        f"- Atwater-Plausibilität (4/4/9/7/2, ±max(5 kcal, 10 %)): {share:.1%} (Mindestwert 95 %); abweichend: {len(bad)}",
        f"- Tabellen: alias {len(data.aliases)}, synonym {len(data.synonyms)} ({len(groups)} Gruppen), term_boost {len(data.term_boost)},"
        f" portion {len(data.portions)}, unit_default {len(data.unit_defaults)}, dish_component {len(data.dish_components)}",
        f"- Smoke (Gate 5, Basis): " + ", ".join(f"„{q}“ {n}" for q, n in smoke.items()),
        f"- Golden-Set (eingefroren {freeze}): Basis recall@300 {rec['found']}/{rec['queries']} = {rec['recall']:.1%}"
        + (f"; nicht gefunden: {', '.join(r['qid'] + ' ' + r['query'] for r in missed)}" if missed else ""),
        "- Gerichte: Nährwerte je 100 g aus den Zutaten und dem Fertiggewicht berechnet; Vitaminverluste beim Garen nicht berücksichtigt.",
    ]
    if licence_text:
        report.append(f"- Lizenzhinweis der Quellseite: „{licence_text[:400]}“")
    report_text = "\n".join(report) + "\n"
    if a.report_dir:
        Path(a.report_dir).mkdir(parents=True, exist_ok=True)
        (Path(a.report_dir) / "REPORT-part.md").write_text(report_text, encoding="utf-8")
    else:
        rp = out / "REPORT.md"
        if rp.is_file():
            rp.write_text(rp.read_text(encoding="utf-8").rstrip() + "\n\n" + report_text, encoding="utf-8")
        else:
            rp.write_text(f"# Lebensmitteldaten {os.environ.get('FOOD_RELEASE_TAG', '')}\n\n" + report_text, encoding="utf-8")
    print(report_text)

    if a.inspect:
        insp = Path(a.inspect)
        insp.mkdir(parents=True, exist_ok=True)
        (insp / "REPORT-basis.md").write_text(report_text, encoding="utf-8")
        (insp / "golden-basis.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        (insp / "atwater-deviations.txt").write_text("\n".join(bad) + "\n", encoding="utf-8")
        rnd = random.Random(20261220)
        sample = rnd.sample(range(len(data.foods)), min(30, len(data.foods)))
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        cols = [c[1] for c in con.execute("PRAGMA table_info(food)")]
        lines = ["\t".join(cols)]
        for i in sorted(sample):
            row = con.execute("SELECT * FROM food WHERE rowid = ?", (i + 1,)).fetchone()
            lines.append("\t".join("" if v is None else str(v) for v in row))
        con.close()
        (insp / "sample-30.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
        (insp / path.name).write_bytes(path.read_bytes())
        if a.print_inspect:
            inspect_log.print_folder(insp)
    if failures:
        raise BuildError("Basis-Paket nicht freigegeben:\n  " + "\n  ".join(failures))
    print(f"Basis-Paket {path} ({size} Bytes, {len(data.foods)} Zeilen) – sha256 {sha_pack}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (BuildError, bls_source.SourceError, bls_reader.HeaderError, bls_reader.ValueFormatError, errata_mod.ErrataError,
            dishes_mod.DishError) as e:
        print(f"::error::{type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(1)
