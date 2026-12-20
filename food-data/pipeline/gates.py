#!/usr/bin/env python3
"""Quality gates 1–11 for the packs a build wrote into dist/ (PLAN 5.10 as amended by PLAN-WEB 6.4).
Any failed gate = exit 1 = no release; the previous release stays valid. Gates 12 (snapshot) and 13
(manifest) belong to publish.py / manifest.py.

    python -I food-data/pipeline/gates.py dist/ --previous-manifest _site_main/food-data/manifest.json [--out out]

| Gate | Check | Pack |
|---|---|---|
| 1 | input freshness: newest OFF change ≤ 10 days before the build (warning above), ≤ 30 days (failure above) | off_at |
| 2 | rows per tier within 90–150 % of the previous release; tier 1 ≥ MIN_TIER1 (off_at); basis ≥ MIN_BASIS rows and 90–150 % | both |
| 3 | share of tier-1 rows with all EU „big 7" (energy, fat, saturates, carbohydrates, sugars, protein, salt) ≥ MIN_BIG7_TIER1 | off_at |
| 4 | known codes (secret FOOD_KNOWN_CODES, one code per line): ≥ 90 % in product or product_stub, else a warning; only the percentage is printed; skipped while the secret is missing | off_at |
| 5 | search smoke with rule substr-v1: basis „semmel", „paradeiser", „topfen", „erdäpfel", „käse" ≥ 1 hit; off_at „milch", „joghurt", „manner" ≥ 1 hit | both |
| 6 | golden recall@300 with substr-v1 (`shared/golden-search.tsv`) ≥ 97 %; skipped (logged) while the file is missing | both |
| 7 | integrity_check ok, schema major, required meta keys, journal_mode delete, meta = file name, pack_kind release | both |
| 8 | size budgets: off_at ≤ 15 MB, basis ≤ 4 MB (MB = 10^6 bytes) | both |
| 9 | licence separation: `sqlite_master` equals the frozen DDL (schema/<pack>.sql) exactly – no extra table, column, index or FTS; licence + source in meta | both |
| 10 | shared test vectors (norm, gtin, gtinCandidates, search-vectors) through the pipeline's own modules | – |
| 11 | 8-digit codes starting with 2 in off_at: > 0 and 70–150 % of the previous release | off_at |

Search packs for gates 5/6: the basis pack of this build, else the live basis pack of the previous
manifest (if it is a real pack); its `synonym` table is applied to both packs (PLAN 5.14 step 4).

`shared/golden-search.tsv` (written by the curation, D3): tab-separated, first line = header.
Columns: `query` (or `q`), `expected` (or `expect`/`ids`/`id`), optional `split`, `pack`, `note`.
`expected` holds one or more ids separated by `|`, `,` or spaces: `basis:<food.id>`,
`off_at:<code>`/`off:<code>`, or a bare code of 8–14 digits (off_at) / any other bare id (basis
`food.id`). A query counts as found when one of its expected ids is among the ≤ 300 candidates of
its pack (highest prior first). Lines starting with `#` are comments.

Writes `<out>/gates.json` and `dist/REPORT.md` (gate table, then a REPORT.md a builder wrote into
dist/, then every `<out>/*/REPORT-part.md`).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sqlite3
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
FOOD_DATA = HERE.parent
sys.path.insert(0, str(HERE))

from common import gtin as gtinmod  # noqa: E402
from common.normalize import norm  # noqa: E402
from common.search import build_synonym_index, candidates, matches_query, query_variants  # noqa: E402

PACK_IDS = ("basis", "off_at")
BUDGET = {"off_at": 15_000_000, "basis": 4_000_000}
EXPECTED_LICENCE = {"off_at": "ODbL-1.0", "basis": "CC-BY-4.0"}
SMOKE = {"basis": ("semmel", "paradeiser", "topfen", "erdäpfel", "käse"), "off_at": ("milch", "joghurt", "manner")}
REL_ROWS = (0.90, 1.50)
REL_EAN8_2 = (0.70, 1.50)
#: calibrated on the first full dry run (S6, run 50685748778, 2026-12-20): tier 1 had 18,945
#: products with 78.0 % „big 7" complete; the floors sit about 20 % / 8 points below that
#: (PLAN 5.10 started from 10,000 and 50 %)
MIN_TIER1 = 15_000
MIN_BIG7_TIER1 = 0.70
MIN_BASIS = 1_000
RECALL_MIN = 0.97
KNOWN_MIN = 0.90
FRESH_WARN_DAYS = 10
FRESH_FAIL_DAYS = 30
#: first line of the REPORT.md gates.py writes (a second run does not take it for a builder's report)
REPORT_MARK = "<!-- REPORT.md: gates.py -->"


@dataclass
class Result:
    gate: str
    pack: str
    status: str  # pass | fail | warn | skip
    detail: str


class Gates:
    def __init__(self) -> None:
        self.results: list[Result] = []

    def add(self, gate: str, pack: str, status: str, detail: str) -> None:
        self.results.append(Result(gate, pack, status, detail))
        mark = {"pass": "ok  ", "fail": "FAIL", "warn": "WARN", "skip": "skip"}[status]
        print(f"Gate {gate:>2} {pack:7} {mark} {detail}", flush=True)
        if status == "fail":
            print(f"::error::Gate {gate} ({pack}): {detail}", flush=True)
        elif status == "warn":
            print(f"::warning::Gate {gate} ({pack}): {detail}", flush=True)

    @property
    def failed(self) -> bool:
        return any(r.status == "fail" for r in self.results)


def ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)


def meta_of(path: Path) -> dict[str, str]:
    con = ro(path)
    try:
        return {k: v for k, v in con.execute("SELECT key, value FROM meta")}
    finally:
        con.close()


def load_contract() -> dict:
    return json.loads((FOOD_DATA / "schema" / "contract.json").read_text(encoding="utf-8"))


def find_packs(dist: Path) -> dict[str, Path]:
    packs: dict[str, Path] = {}
    for p in sorted(dist.glob("*.sqlite")):
        try:
            pid = meta_of(p).get("pack_id")
        except sqlite3.Error:
            pid = p.name.split("-", 1)[0]
        if pid in packs:
            raise SystemExit(f"zwei Pakete {pid} in {dist}: {packs[pid].name}, {p.name}")
        packs[pid or p.name] = p
    return packs


def previous_packs(manifest_path: Path | None) -> dict[str, Path]:
    """Real (non-fixture) packs of the previous manifest that exist next to it."""
    if not manifest_path or not manifest_path.is_file():
        return {}
    try:
        m = json.loads(manifest_path.read_text(encoding="utf-8"))
    except ValueError:
        return {}
    out: dict[str, Path] = {}
    for e in m.get("packs", []) if isinstance(m, dict) else []:
        if not isinstance(e, dict) or e.get("kind") == "fixture" or "-test" in str(e.get("version", "")):
            continue
        f = manifest_path.parent / str(e.get("file", ""))
        if e.get("id") in PACK_IDS and f.is_file() and e["id"] not in out:
            out[e["id"]] = f
    return out


# --------------------------------------------------------------------------------------------
# gate helpers


def ddl_objects(sql: str) -> set[tuple[str, str, str, str]]:
    con = sqlite3.connect(":memory:")
    try:
        con.executescript(sql)
        return {(t, n, tb, re.sub(r"\s+", " ", s or "").strip()) for t, n, tb, s in con.execute("SELECT type, name, tbl_name, sql FROM sqlite_master")}
    finally:
        con.close()


def pack_objects(path: Path) -> set[tuple[str, str, str, str]]:
    con = ro(path)
    try:
        return {(t, n, tb, re.sub(r"\s+", " ", s or "").strip()) for t, n, tb, s in con.execute("SELECT type, name, tbl_name, sql FROM sqlite_master")}
    finally:
        con.close()


def search_rows(path: Path, pack: str) -> list[tuple[int, str, int]]:
    con = ro(path)
    try:
        if pack == "off_at":
            return [(g, t, p) for g, t, p in con.execute("SELECT gtin, search_text, pop FROM product ORDER BY gtin")]
        return [(r, t, k) for r, t, k in con.execute("SELECT rowid, search_text, rank FROM food ORDER BY rowid")]
    finally:
        con.close()


def synonyms_from(basis: Path | None) -> list[list[str]]:
    if basis is None:
        return []
    con = ro(basis)
    try:
        groups: dict[int, list[str]] = {}
        for grp, term in con.execute("SELECT grp, term_norm FROM synonym ORDER BY grp, term_norm"):
            groups.setdefault(grp, []).append(term)
        return list(groups.values())
    except sqlite3.Error:
        return []
    finally:
        con.close()


def rows_by_tier(meta: dict[str, str]) -> dict[str, int]:
    try:
        v = json.loads(meta.get("rows_by_tier") or "{}")
        return {str(k): int(n) for k, n in v.items()}
    except (ValueError, TypeError):
        return {}


def ean8_2_count(path: Path) -> int:
    con = ro(path)
    try:
        return con.execute("SELECT count(*) FROM product WHERE gtin BETWEEN 20000000 AND 29999999").fetchone()[0]
    finally:
        con.close()


def parse_golden(path: Path) -> list[dict]:
    lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    if not lines:
        return []
    header = [h.strip().lower() for h in lines[0].split("\t")]

    def col(*names: str) -> int | None:
        for n in names:
            if n in header:
                return header.index(n)
        return None

    qi, ei = col("query", "q"), col("expected", "expect", "ids", "id", "expected_ids")
    si, pi = col("split"), col("pack")
    if qi is None or ei is None:
        raise ValueError(f"{path.name}: Kopfzeile braucht die Spalten query und expected (gefunden: {header})")
    out = []
    for ln in lines[1:]:
        cells = ln.split("\t")
        if len(cells) <= max(qi, ei):
            continue
        ids = []
        for raw in re.split(r"[|,\s]+", cells[ei].strip()):
            if not raw:
                continue
            if ":" in raw:
                pk, rid = raw.split(":", 1)
                pk = "off_at" if pk in ("off", "off_at", "product") else "basis" if pk in ("basis", "food") else pk
            elif re.fullmatch(r"\d{8,14}", raw):
                pk, rid = "off_at", raw
            else:
                pk, rid = "basis", raw
            ids.append((pk, rid))
        out.append({
            "query": cells[qi].strip(),
            "ids": ids,
            "split": cells[si].strip() if si is not None and si < len(cells) else "",
            "pack": cells[pi].strip() if pi is not None and pi < len(cells) else "",
        })
    return out


# --------------------------------------------------------------------------------------------
# gates


def gate_vectors(g: Gates) -> None:
    tv = json.loads((FOOD_DATA / "shared" / "test-vectors.json").read_text(encoding="utf-8"))
    sv = json.loads((FOOD_DATA / "shared" / "search-vectors.json").read_text(encoding="utf-8"))
    bad = []
    for c in tv["norm"]:
        if norm(c["in"]) != c["out"]:
            bad.append(f"norm({c['in']!r})")
    for c in tv["gtin"]:
        r = gtinmod.normalize_gtin(c["in"], c.get("format"))
        if r.cls != c["cls"] or ("gtin14" in c and r.gtin14 != c["gtin14"]):
            bad.append(f"gtin({c['in']!r})")
    for c in tv["gtinCandidates"]:
        if [x.gtin14 for x in gtinmod.gtin_candidates(c["in"], c.get("format"))] != c["out"]:
            bad.append(f"gtinCandidates({c['in']!r})")
    syn = build_synonym_index(sv["synonyms"])
    for c in sv["cases"]:
        vs = query_variants(c["q"], syn)
        got = [r["id"] for r in sv["rows"] if matches_query(r["search_text"], vs)]
        if got != c["ids"]:
            bad.append(f"search({c['q']!r})")
    n = len(tv["norm"]) + len(tv["gtin"]) + len(tv["gtinCandidates"]) + len(sv["cases"])
    g.add("10", "-", "fail" if bad else "pass", f"{n - len(bad)}/{n} Vektoren" + (f"; falsch: {', '.join(bad[:8])}" if bad else ""))


def gate_structure(g: Gates, pid: str, path: Path, contract: dict, build_date: str | None) -> dict[str, str]:
    problems = []
    meta: dict[str, str] = {}
    try:
        con = ro(path)
        try:
            ic = [r[0] for r in con.execute("PRAGMA integrity_check")]
            jm = str(con.execute("PRAGMA journal_mode").fetchone()[0]).lower()
            ps = con.execute("PRAGMA page_size").fetchone()[0]
            meta = {k: v for k, v in con.execute("SELECT key, value FROM meta")}
        finally:
            con.close()
    except sqlite3.Error as e:
        g.add("7", pid, "fail", f"{path.name}: keine lesbare SQLite-Datei ({e})")
        return {}
    if ic != ["ok"]:
        problems.append(f"integrity_check {ic[:3]}")
    header = path.read_bytes()[:100]
    if jm != "delete" or header[18:20] != b"\x01\x01":
        problems.append(f"journal_mode {jm} / Dateikopf {header[18]}.{header[19]} (WAL im Kopf, erwartet Rollback-Journal DELETE)")
    if ps != 4096:
        problems.append(f"page_size {ps}")
    missing = [k for k in contract["required_meta_keys"] if k not in meta]
    if missing:
        problems.append("meta ohne " + ", ".join(missing))
    try:
        major = int(str(meta.get("schema_version", "")).split(".")[0])
    except ValueError:
        major = -1
    if major != contract["schema_major"]:
        problems.append(f"schema_version {meta.get('schema_version')!r} ≠ Major {contract['schema_major']}")
    if meta.get("pack_id") != pid:
        problems.append(f"pack_id {meta.get('pack_id')!r}")
    if path.name != f"{pid}-{meta.get('data_version')}.sqlite":
        problems.append(f"Dateiname ≠ {pid}-<data_version>.sqlite (data_version {meta.get('data_version')!r})")
    if pid == "off_at" and build_date and meta.get("data_version") != build_date:
        problems.append(f"data_version {meta.get('data_version')} ≠ Build-Datum {build_date}")
    if meta.get("search_rule") != contract["search_rule"]:
        problems.append(f"search_rule {meta.get('search_rule')!r}")
    if meta.get("pack_kind") != "release":
        problems.append(f"pack_kind {meta.get('pack_kind')!r} (echte Builds: release)")
    try:
        con = ro(path)
        main = contract["pack_main_table"][pid]
        n = con.execute(f"SELECT count(*) FROM {main}").fetchone()[0]
        con.close()
        if str(n) != str(meta.get("rows")):
            problems.append(f"meta.rows {meta.get('rows')} ≠ {n} Zeilen in {main}")
    except (sqlite3.Error, KeyError) as e:
        problems.append(f"Zeilen nicht zählbar ({e})")
    g.add("7", pid, "fail" if problems else "pass", "; ".join(problems) if problems else f"integrity ok, Schema {meta.get('schema_version')}, Meta vollständig, journal_mode delete, page_size 4096")
    return meta


def gate_licence(g: Gates, pid: str, path: Path, meta: dict[str, str]) -> None:
    want = ddl_objects((FOOD_DATA / "schema" / f"{'off' if pid == 'off_at' else pid}.sql").read_text(encoding="utf-8"))
    have = pack_objects(path)
    problems = []
    extra = sorted(f"{t} {n}" for t, n, _, _ in have - want)
    missing = sorted(f"{t} {n}" for t, n, _, _ in want - have)
    if extra:
        problems.append("nicht im DDL: " + ", ".join(extra))
    if missing:
        problems.append("fehlt/abweichend: " + ", ".join(missing))
    if meta.get("licence") != EXPECTED_LICENCE[pid]:
        problems.append(f"licence {meta.get('licence')!r}")
    if pid == "off_at" and (meta.get("source") != "Open Food Facts" or meta.get("contents_licence") != "DbCL-1.0"):
        problems.append("off_at-Quelle/Inhaltslizenz nicht Open Food Facts/DbCL-1.0")
    if pid == "basis" and "open food facts" in (meta.get("source", "") + meta.get("attribution_de", "")).lower():
        problems.append("basis nennt Open Food Facts als Quelle")
    g.add("9", pid, "fail" if problems else "pass", "; ".join(problems) if problems else f"sqlite_master = schema/{'off' if pid == 'off_at' else pid}.sql ({len(have)} Objekte), Lizenz {meta.get('licence')}")


def gate_size(g: Gates, pid: str, path: Path) -> None:
    size = path.stat().st_size
    lim = BUDGET[pid]
    g.add("8", pid, "pass" if size <= lim else "fail", f"{size:,} Bytes (Budget {lim:,})")


def gate_freshness(g: Gates, meta: dict[str, str], build_date: str | None) -> None:
    src = meta.get("source_max_last_modified") or ""
    try:
        newest = dt.datetime.strptime(src[:10], "%Y-%m-%d").date()
    except ValueError:
        g.add("1", "off_at", "fail", f"source_max_last_modified fehlt/ungültig ({src!r})")
        return
    ref = dt.date.fromisoformat(build_date) if build_date else dt.datetime.now(dt.timezone.utc).date()
    age = (ref - newest).days
    status = "fail" if age > FRESH_FAIL_DAYS else "warn" if age > FRESH_WARN_DAYS else "pass"
    g.add("1", "off_at", status, f"jüngste Änderung {src} ({age} Tage alt; Warnung > {FRESH_WARN_DAYS}, Fehler > {FRESH_FAIL_DAYS})")


def gate_rows(g: Gates, pid: str, meta: dict[str, str], prev_meta: dict[str, str] | None) -> None:
    problems, notes = [], []
    if pid == "off_at":
        cur = rows_by_tier(meta)
        if cur.get("1", 0) < MIN_TIER1:
            problems.append(f"Stufe 1 {cur.get('1', 0):,} < {MIN_TIER1:,}")
        notes.append("Stufen " + ", ".join(f"{k}: {v:,}" for k, v in sorted(cur.items())))
        if prev_meta:
            prev = rows_by_tier(prev_meta)
            for t in ("1", "2", "3"):
                if prev.get(t):
                    r = cur.get(t, 0) / prev[t]
                    if not REL_ROWS[0] <= r <= REL_ROWS[1]:
                        problems.append(f"Stufe {t}: {cur.get(t, 0):,} = {r * 100:.0f} % des vorigen Stands ({prev[t]:,})")
            notes.append(f"vorher {prev_meta.get('data_version')}: " + ", ".join(f"{k}: {v:,}" for k, v in sorted(prev.items())))
        else:
            notes.append("kein voriges off_at (erster Stand) – Vergleich übersprungen")
    else:
        n = int(meta.get("rows") or 0)
        if n < MIN_BASIS:
            problems.append(f"{n:,} Zeilen < {MIN_BASIS:,}")
        notes.append(f"{n:,} Zeilen")
        if prev_meta and int(prev_meta.get("rows") or 0) > 0:
            r = n / int(prev_meta["rows"])
            if not REL_ROWS[0] <= r <= REL_ROWS[1]:
                problems.append(f"{r * 100:.0f} % des vorigen Stands ({prev_meta['rows']})")
            notes.append(f"vorher {prev_meta.get('data_version')}: {prev_meta.get('rows')}")
    g.add("2", pid, "fail" if problems else "pass", "; ".join(problems + notes))


def gate_big7(g: Gates, path: Path) -> None:
    con = ro(path)
    try:
        n, full = con.execute(
            "SELECT count(*), count(*) FILTER (WHERE fat_dg IS NOT NULL AND sat_fat_dg IS NOT NULL AND carbs_dg IS NOT NULL"
            " AND sugars_dg IS NOT NULL AND protein_dg IS NOT NULL AND salt_mg IS NOT NULL) FROM product WHERE tier = 1"
        ).fetchone()
    finally:
        con.close()
    share = full / n if n else 0.0
    g.add("3", "off_at", "pass" if share >= MIN_BIG7_TIER1 else "fail", f"Stufe 1: {share * 100:.1f} % mit allen „Big 7“ ({full:,}/{n:,}; Minimum {MIN_BIG7_TIER1 * 100:.0f} %)")


def gate_known(g: Gates, path: Path) -> str | None:
    raw = os.environ.get("FOOD_KNOWN_CODES", "")
    codes = [ln.strip() for ln in raw.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    if not codes:
        g.add("4", "off_at", "skip", "Secret FOOD_KNOWN_CODES nicht gesetzt (nach dem iPhone-Test des Besitzers) – übersprungen")
        return None
    con = ro(path)
    found = 0
    try:
        for c in codes:
            for cand in gtinmod.gtin_candidates(c):
                if con.execute("SELECT 1 FROM product WHERE gtin = ? UNION ALL SELECT 1 FROM product_stub WHERE gtin = ?", (cand.key, cand.key)).fetchone():
                    found += 1
                    break
    finally:
        con.close()
    share = found / len(codes)
    text = f"{found} von {len(codes)} bekannten Codes gefunden · {share * 100:.0f} %"
    g.add("4", "off_at", "pass" if share >= KNOWN_MIN else "warn", text + ("" if share >= KNOWN_MIN else f" (< {KNOWN_MIN * 100:.0f} %: Warnung, kein Fehler)"))
    return text


def gate_smoke(g: Gates, search: dict[str, Path], syn: list[list[str]]) -> None:
    idx = build_synonym_index(syn)
    for pid, queries in SMOKE.items():
        if pid not in search:
            g.add("5", pid, "skip", "kein Paket in diesem Build und kein echtes im bisherigen Manifest")
            continue
        rows = search_rows(search[pid], pid)
        misses, hits = [], []
        for q in queries:
            n = len(candidates(rows, query_variants(q, idx)))
            hits.append(f"„{q}“ {n}")
            if n == 0:
                misses.append(q)
        g.add("5", pid, "fail" if misses else "pass", ", ".join(hits) + (f"; ohne Treffer: {', '.join(misses)}" if misses else ""))


def gate_golden(g: Gates, golden: Path, search: dict[str, Path], syn: list[list[str]]) -> dict | None:
    if not golden.is_file():
        g.add("6", "-", "skip", f"{golden.relative_to(FOOD_DATA.parent) if golden.is_relative_to(FOOD_DATA.parent) else golden} fehlt noch (Kuratierung) – Golden-Recall übersprungen")
        return None
    try:
        items = parse_golden(golden)
    except ValueError as e:
        g.add("6", "-", "fail", str(e))
        return None
    idx = build_synonym_index(syn)
    rows = {pid: search_rows(p, pid) for pid, p in search.items()}
    basis_ids: dict[str, int] = {}
    if "basis" in search:
        con = ro(search["basis"])
        basis_ids = {i: r for r, i in con.execute("SELECT rowid, id FROM food")}
        con.close()
    total = found = skipped = 0
    misses: list[str] = []
    for it in items:
        wanted: dict[str, set[int]] = {}
        for pk, rid in it["ids"]:
            if pk == "off_at":
                keys = {c.key for c in gtinmod.gtin_candidates(rid)} | ({int(rid)} if rid.isdigit() else set())
                wanted.setdefault("off_at", set()).update(keys)
            elif pk == "basis" and rid in basis_ids:
                wanted.setdefault("basis", set()).add(basis_ids[rid])
            elif pk == "basis" and rid.startswith("#") and rid[1:].isdigit():
                wanted.setdefault("basis", set()).add(int(rid[1:]))
        packs = [p for p in wanted if p in rows]
        if not packs:
            skipped += 1
            continue
        total += 1
        vs = query_variants(it["query"], idx)
        ok = any(set(candidates(rows[p], vs)) & wanted[p] for p in packs)
        found += ok
        if not ok:
            misses.append(it["query"])
    if total == 0:
        g.add("6", "-", "skip", f"keine prüfbare Abfrage ({len(items)} Zeilen, {skipped} ohne passendes Paket/Id)")
        return None
    recall = found / total
    g.add("6", "-", "pass" if recall >= RECALL_MIN else "fail",
          f"Recall@300 {recall * 100:.1f} % ({found}/{total}; Minimum {RECALL_MIN * 100:.0f} %; {skipped} ohne Paket/Id übersprungen)"
          + (f"; verfehlt: {', '.join(misses[:15])}" if misses else ""))
    return {"recall": recall, "found": found, "total": total, "skipped": skipped, "misses": misses}


def gate_restricted(g: Gates, path: Path, prev: Path | None) -> None:
    n = ean8_2_count(path)
    problems = [] if n > 0 else ["keine 8-stelligen 2…-Codes (Filter-Fehler?)"]
    note = ""
    if prev is not None:
        p = ean8_2_count(prev)
        if p > 0:
            r = n / p
            note = f"; vorher {p:,} ({r * 100:.0f} %)"
            if not REL_EAN8_2[0] <= r <= REL_EAN8_2[1]:
                problems.append(f"{r * 100:.0f} % des vorigen Stands (erlaubt 70–150 %)")
    else:
        note = "; kein voriges off_at – Vergleich übersprungen"
    g.add("11", "off_at", "fail" if problems else "pass", f"{n:,} EAN-8 2…" + note + ("; " + "; ".join(problems) if problems else ""))


# --------------------------------------------------------------------------------------------
# report


def compose_report(dist: Path, out: Path, g: Gates, packs: dict[str, Path], builder_report: str | None) -> None:
    tag = os.environ.get("FOOD_RELEASE_TAG", "")
    lines = [REPORT_MARK, f"# Lebensmitteldaten {tag}".rstrip(), ""]
    built = os.environ.get("FOOD_BUILT_AT")
    commit = os.environ.get("FOOD_PIPELINE_COMMIT")
    if built or commit:
        lines += [f"Erstellt: {built or '?'} · Pipeline-Commit `{commit or '?'}`", ""]
    lines += ["| Paket | Datei | Größe | Zeilen | Lizenz |", "|---|---|---:|---:|---|"]
    for pid, p in sorted(packs.items()):
        m = meta_of(p)
        lines.append(f"| {pid} | `{p.name}` | {p.stat().st_size:,} | {int(m.get('rows') or 0):,} | {m.get('licence')} |")
    lines += ["", "## Qualitäts-Gates", "", "| Gate | Paket | Ergebnis | Detail |", "|---|---|---|---|"]
    word = {"pass": "bestanden", "fail": "**FEHLER**", "warn": "Warnung", "skip": "übersprungen"}
    for r in g.results:
        lines.append(f"| {r.gate} | {r.pack} | {word[r.status]} | {r.detail.replace('|', '/')} |")
    lines.append("")
    if builder_report:
        lines += [builder_report.strip(), ""]
    for part in sorted(out.glob("*/REPORT-part.md")):
        lines += [part.read_text(encoding="utf-8").strip(), ""]
    (dist / "REPORT.md").write_text("\n".join(lines), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dist")
    ap.add_argument("--previous-manifest", help="bisheriges manifest.json (food-data/ von main)")
    ap.add_argument("--out", default="out")
    ap.add_argument("--golden", default=str(FOOD_DATA / "shared" / "golden-search.tsv"))
    ap.add_argument("--build-date", default=os.environ.get("FOOD_DATE"))
    a = ap.parse_args(argv)
    dist, out = Path(a.dist), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    contract = load_contract()
    packs = find_packs(dist)
    unknown = [k for k in packs if k not in PACK_IDS]
    g = Gates()
    for k in unknown:
        g.add("7", k, "fail", f"unbekanntes Paket {packs[k].name}")
    packs = {k: v for k, v in packs.items() if k in PACK_IDS}
    if not packs:
        g.add("7", "-", "fail", f"kein Paket in {dist}")
    prev = previous_packs(Path(a.previous_manifest) if a.previous_manifest else None)
    builder_report = None
    if (dist / "REPORT.md").is_file():
        text = (dist / "REPORT.md").read_text(encoding="utf-8")
        builder_report = None if text.startswith(REPORT_MARK) else text

    gate_vectors(g)
    metas: dict[str, dict[str, str]] = {}
    for pid, path in sorted(packs.items()):
        meta = gate_structure(g, pid, path, contract, a.build_date)
        metas[pid] = meta
        gate_size(g, pid, path)
        gate_licence(g, pid, path, meta)
        if pid == "off_at":
            gate_freshness(g, meta, a.build_date)
            gate_big7(g, path)
            gate_known(g, path)
            gate_restricted(g, path, prev.get("off_at"))
        prev_meta = meta_of(prev[pid]) if pid in prev else None
        if prev_meta is not None and prev_meta.get("data_version") == meta.get("data_version"):
            prev_meta = None
        gate_rows(g, pid, meta, prev_meta)
    search = dict(packs)
    if "basis" not in search and "basis" in prev:
        search["basis"] = prev["basis"]
    syn = synonyms_from(search.get("basis"))
    if packs:
        gate_smoke(g, {k: v for k, v in search.items()}, syn)
        golden = gate_golden(g, Path(a.golden), search, syn)
    else:
        golden = None
    g.results.sort(key=lambda r: (int(r.gate) if r.gate.isdigit() else 99, r.pack))
    (out / "gates.json").write_text(
        json.dumps({"ok": not g.failed, "results": [asdict(r) for r in g.results], "golden": golden}, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    compose_report(dist, out, g, packs, builder_report)
    print(("Gates FEHLGESCHLAGEN" if g.failed else "Gates bestanden") + f" – {sum(r.status == 'fail' for r in g.results)} Fehler, "
          f"{sum(r.status == 'warn' for r in g.results)} Warnungen, {sum(r.status == 'skip' for r in g.results)} übersprungen")
    return 1 if g.failed else 0


if __name__ == "__main__":
    sys.exit(main())
