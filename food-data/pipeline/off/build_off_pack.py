#!/usr/bin/env python3
"""Builds `off_at-<YYYY-MM-DD>.sqlite` from the Open Food Facts Parquet export (PLAN 5.5, 5.6,
5.8, 5.9 as amended by PLAN-WEB 4.4, 4.5, 6.3).

    python -I food-data/pipeline/off/build_off_pack.py --in "$WORK/food.parquet" --source "$WORK/source.json" \
        --duckdb "$WORK/off.duckdb" --out dist/ [--report-dir out/off_at]

Steps (runner hardening of PLAN 5.4/5.5: file-backed DuckDB in the work dir with the most free
space, threads/memory from DUCK_THREADS/DUCK_MEM (4 / 10GB), temp dir there, one streaming COPY,
Python in Arrow batches of 50,000 rows, never the whole export as Python objects):

1. `extract_off.sql`: selection AT ∪ DE ∪ Austrian GS1 prefix → `off_rows.parquet` (+ freshness).
2. Diagnostics of the extract (units, value sets, states) → `<report-dir>/diagnostics.json`.
3. Pass 1: brands of tiers 1 ∪ 2 (tier-3 context).
4. Pass 2: per-row rules (off/rows.py) → staging SQLite in the work dir.
5. Dedup: one row per GTIN-14 key (winner: product over stub, higher q, newer last_modified, more
   scans, then the code; the best tier of the key is kept); near-duplicate groups (`grp`).
6. Pack per schema/off.sql with `search_text` (common/search.py, heads from shared/heads.txt),
   fitted into 15 MB (off/pack.py), meta per PLAN 5.8 / contract.json.
7. `<report-dir>/REPORT-part.md`, `build.json`, `sample.tsv` (gates.py merges the report part into
   dist/REPORT.md).

Meta comes from FOOD_DATE, FOOD_BUILT_AT, FOOD_RELEASE_URL, FOOD_PIPELINE_REPO, FOOD_PIPELINE_COMMIT
(the workflow's builder interface). Only Open Food Facts data goes into the pack (PLAN 5.2 rule 1).
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import os
import random
import resource
import shutil
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PIPELINE = HERE.parent
FOOD_DATA = PIPELINE.parent
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(HERE))

from common.normalize import norm  # noqa: E402
from common.search import RULE, load_heads  # noqa: E402
import pack as packmod  # noqa: E402
import rows as rowmod  # noqa: E402

LICENCE_URL = "https://opendatacommons.org/licenses/odbl/1-0/"
ATTRIBUTION_DE = "Produktdaten: © Open Food Facts-Mitwirkende · Lizenz: ODbL"
SOURCE_URL = "https://world.openfoodfacts.org"
BATCH = 50_000

STAGE_COLUMNS = (
    "gtin", "code", "kind", "code_kind", "name", "brand", "quantity", "tier", "last_modified", "scans",
    "completeness", "popularity_key", "basis", "package_qty", "serving_qty", "serving_label", "kcal_x10",
    "fat_dg", "sat_fat_dg", "carbs_dg", "sugars_dg", "fiber_dg", "protein_dg", "salt_mg", "q", "pop",
    "flags", "search_text", "nkey", "rclass", "name_lang", "estimate_like", "stub_reason",
)


def iso(ts: int | None) -> str | None:
    if ts is None:
        return None
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Steps:
    def __init__(self, work: Path):
        self.work = work
        self.items: list[dict] = []
        self.t0 = time.monotonic()
        self._t = self.t0

    def done(self, name: str, **extra) -> None:
        now = time.monotonic()
        du = shutil.disk_usage(self.work)
        e = {
            "step": name,
            "seconds": round(now - self._t, 1),
            "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
            "disk_free_gb": round(du.free / 1e9, 1),
            **extra,
        }
        self._t = now
        self.items.append(e)
        print(f"[{name}] {e['seconds']} s · RSS {e['peak_rss_mb']} MB · frei {e['disk_free_gb']} GB {extra or ''}", flush=True)


def duck_connect(path: Path, work: Path):
    import duckdb

    con = duckdb.connect(str(path))
    threads = int(os.environ.get("DUCK_THREADS", "4"))
    mem = os.environ.get("DUCK_MEM", "10GB")
    con.execute(f"SET threads = {threads}")
    con.execute(f"SET memory_limit = '{mem}'")
    (work / "duck").mkdir(parents=True, exist_ok=True)
    con.execute(f"SET temp_directory = '{sql_str(str(work / 'duck'))[1:-1]}'")
    con.execute("SET preserve_insertion_order = false")
    return con, threads, mem


def sql_str(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def extract(con, src: Path, dest: Path) -> None:
    sql = (HERE / "extract_off.sql").read_text(encoding="utf-8")
    sql = sql.replace("{src}", sql_str(str(src))).replace("{dest}", sql_str(str(dest)))
    con.execute(sql)


def freshness(con, src: Path) -> dict:
    r = con.execute(f"SELECT max(last_modified_t), count(*) FROM read_parquet({sql_str(str(src))})").fetchone()
    return {"max_last_modified_t": int(r[0]) if r[0] is not None else None, "source_rows": int(r[1])}


def diagnostics(con, rows_path: Path) -> dict:
    """Facts about the extract that the reader rules depend on (units per schema bucket, value sets,
    nutrition states) – recorded with every build."""
    src = f"read_parquet({sql_str(str(rows_path))})"
    out: dict = {}

    def q(name: str, sql: str) -> None:
        try:
            cur = con.execute(sql)
            cols = [d[0] for d in cur.description]
            out[name] = [dict(zip(cols, r)) for r in cur.fetchall()]
        except Exception as e:  # noqa: BLE001 - diagnostics never stop the build
            out[name] = {"error": f"{type(e).__name__}: {e}"}

    bucket = "CASE WHEN coalesce(schema_version, 0) >= 1003 THEN 'ge1003' ELSE 'lt1003' END"
    q("rows", f"SELECT {bucket} AS bucket, count(*) AS rows, count(*) FILTER (WHERE c_at) AS at, count(*) FILTER (WHERE c_de) AS de FROM {src} GROUP BY 1 ORDER BY 1")
    parts = []
    for col in ("n_kcal", "n_kj", "n_energy", "n_fat", "n_carbs", "n_protein", "n_salt", "n_sodium", "n_fiber", "n_alcohol"):
        parts.append(
            f"SELECT {bucket} AS bucket, '{col}' AS nutrient, {col}.unit AS unit, count(*) AS rows, "
            f"count({col}.\"100g\") AS with_100g, count({col}.serving) AS with_serving, count({col}.prepared_100g) AS with_prepared, "
            f"median({col}.\"100g\") AS median_100g, quantile_cont({col}.\"100g\", 0.9) AS p90_100g "
            f"FROM {src} WHERE {col} IS NOT NULL GROUP BY 1, 2, 3"
        )
    q("units", " UNION ALL ".join(parts) + " ORDER BY 2, 1, 4 DESC")
    q("prepared_units", f"SELECT {bucket} AS bucket, n_kcal.prepared_unit AS unit, count(*) AS rows FROM {src} WHERE n_kcal.prepared_100g IS NOT NULL GROUP BY 1, 2 ORDER BY 3 DESC")
    q("nutrition_data_per", f"SELECT {bucket} AS bucket, nutrition_data_per, count(*) AS rows FROM {src} GROUP BY 1, 2 ORDER BY 3 DESC")
    q("no_nutrition_data", f"SELECT {bucket} AS bucket, no_nutrition_data, count(*) AS rows FROM {src} GROUP BY 1, 2 ORDER BY 3 DESC")
    q("states_nutrition", f"SELECT {bucket} AS bucket, t AS tag, count(*) AS rows FROM (SELECT schema_version, unnest(st_nutrition) AS t FROM {src}) GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 40")
    q("misc_nutrition", f"SELECT {bucket} AS bucket, t AS tag, count(*) AS rows FROM (SELECT schema_version, unnest(misc_nutrition) AS t FROM {src}) GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 60")
    q("fiber_share", f"SELECT {bucket} AS bucket, count(*) FILTER (WHERE n_fiber IS NOT NULL) AS with_fiber, count(*) FILTER (WHERE n_fat IS NOT NULL) AS with_fat, count(*) AS rows FROM {src} GROUP BY 1 ORDER BY 1")
    q("product_quantity_unit", f"SELECT product_quantity_unit, count(*) AS rows FROM {src} GROUP BY 1 ORDER BY 2 DESC LIMIT 15")
    return out


def brand_counts(rows_path: Path) -> dict[str, int]:
    import pyarrow.parquet as pq

    counts: collections.Counter = collections.Counter()
    f = pq.ParquetFile(rows_path)
    for b in f.iter_batches(batch_size=BATCH, columns=["code", "brands", "c_at"]):
        for code, brands, c_at in zip(b.column("code").to_pylist(), b.column("brands").to_pylist(), b.column("c_at").to_pylist()):
            if c_at or rowmod.AT_PREFIX.fullmatch(code or ""):
                nb = norm(rowmod.first_brand(brands))
                if nb:
                    counts[nb] += 1
    return dict(counts)


def stage(rows_path: Path, stage_path: Path, ctx: rowmod.Context) -> dict:
    """Pass 2 into the staging DB; returns counters."""
    import pyarrow.parquet as pq

    stage_path.unlink(missing_ok=True)
    con = sqlite3.connect(stage_path, isolation_level=None)
    con.execute("PRAGMA journal_mode = OFF")
    con.execute("PRAGMA synchronous = OFF")
    con.execute(f"CREATE TABLE cand ({', '.join(STAGE_COLUMNS)})")
    drops: collections.Counter = collections.Counter()
    seen = 0
    by_tier_in: collections.Counter = collections.Counter()
    nutri_sets: collections.Counter = collections.Counter()
    flags_c: collections.Counter = collections.Counter()
    estimate_like = collections.Counter()
    foreign = collections.Counter()
    f = pq.ParquetFile(rows_path)
    marks = ", ".join("?" for _ in STAGE_COLUMNS)
    con.execute("BEGIN")
    for batch in f.iter_batches(batch_size=BATCH):
        out = []
        for rec in batch.to_pylist():
            seen += 1
            by_tier_in[str(rowmod.tier_base(rec.get("code") or "", rec.get("c_at")))] += 1
            row, why = rowmod.process(rec, ctx)
            if row is None:
                drops[why] += 1
                if why == "tier3_foreign_brand":
                    foreign[norm(rowmod.first_brand(rec.get("brands")))] += 1
                continue
            if row.kind == "stub":
                drops[f"stub:{row.stub_reason}"] += 1
            else:
                for b in range(7):
                    if row.flags & (1 << b):
                        flags_c[f"bit{b}"] += 1
                if row.estimate_like:
                    estimate_like[str(row.tier)] += 1
            out.append(tuple(getattr(row, c) if c != "estimate_like" else int(row.estimate_like) for c in STAGE_COLUMNS))
        con.executemany(f"INSERT INTO cand VALUES ({marks})", out)
    con.execute("COMMIT")
    con.close()
    return {
        "rows_read": seen,
        "selection_by_base_tier": dict(sorted(by_tier_in.items())),
        "drops": dict(sorted(drops.items(), key=lambda kv: -kv[1])),
        "flags": dict(sorted(flags_c.items())),
        "estimate_like_by_tier": dict(sorted(estimate_like.items())),
        "foreign_brands_top": foreign.most_common(25),
    }


def dedup(stage_path: Path) -> tuple[list[dict], list[dict], dict]:
    con = sqlite3.connect(stage_path)
    con.row_factory = sqlite3.Row
    con.execute(
        """CREATE TABLE ranked AS SELECT *,
             ROW_NUMBER() OVER (PARTITION BY gtin ORDER BY (kind = 'product') DESC, q DESC,
                                coalesce(last_modified, 0) DESC, scans DESC, code ASC) AS rn,
             MIN(tier) OVER (PARTITION BY gtin) AS best_tier,
             COUNT(*) OVER (PARTITION BY gtin) AS n_key,
             SUM(code_kind = 'upce') OVER (PARTITION BY gtin) AS n_upce,
             SUM(kind = 'product') OVER (PARTITION BY gtin) AS n_products
           FROM cand"""
    )
    st = con.execute(
        """SELECT count(*) FILTER (WHERE rn = 1 AND n_key > 1) AS keys_with_collisions,
                  count(*) FILTER (WHERE rn > 1) AS rows_dropped,
                  count(*) FILTER (WHERE rn = 1 AND n_key > 1 AND n_upce > 0) AS upce_pairs,
                  count(*) FILTER (WHERE rn = 1 AND n_upce > 0) AS upce_keys,
                  count(*) FILTER (WHERE rn = 1 AND n_key > 1 AND n_products > 1) AS product_collisions,
                  count(*) FILTER (WHERE rn = 1 AND kind = 'product' AND best_tier < tier) AS tier_raised
           FROM ranked"""
    ).fetchone()
    stats = dict(st)
    products, stubs = [], []
    for r in con.execute("SELECT * FROM ranked WHERE rn = 1 ORDER BY gtin"):
        d = dict(r)
        d["tier"] = d.pop("best_tier")
        for k in ("rn", "n_key", "n_upce", "n_products"):
            d.pop(k, None)
        (products if d["kind"] == "product" else stubs).append(d)
    con.close()
    return products, stubs, stats


def build_meta(env: dict, source: dict, fresh: dict, products: list[dict], stubs, contract: dict) -> dict[str, str]:
    return {
        "schema_version": f"{contract['schema_major']}.0",
        "pack_id": "off_at",
        "data_version": env["date"],
        "built_at": env["built_at"],
        "licence": "ODbL-1.0",
        "licence_url": LICENCE_URL,
        "contents_licence": "DbCL-1.0",
        "attribution_de": ATTRIBUTION_DE,
        "source": "Open Food Facts",
        "source_url": SOURCE_URL,
        "source_snapshot": f"huggingface.co/datasets/{source.get('hf_repo', 'openfoodfacts/product-database')}@{source.get('hf_sha')}/{source.get('file', 'food.parquet')}",
        "source_max_last_modified": iso(fresh.get("max_last_modified_t")) or "",
        "release_url": env["release_url"],
        "pipeline_repo": env["pipeline_repo"],
        "pipeline_commit": env["pipeline_commit"],
        "rows": str(len(products)),
        "rows_by_tier": packmod.rows_by_tier(products, stubs),
        "search_rule": contract["search_rule"],
        "pack_kind": "release",
    }


def env_values(a) -> dict:
    def need(name: str, default: str | None = None) -> str:
        v = os.environ.get(name, default)
        if not v:
            raise SystemExit(f"Umgebungsvariable {name} fehlt (Builder-Schnittstelle des Workflows)")
        return v

    return {
        "date": need("FOOD_DATE"),
        "built_at": need("FOOD_BUILT_AT"),
        "release_url": need("FOOD_RELEASE_URL"),
        "pipeline_repo": need("FOOD_PIPELINE_REPO"),
        "pipeline_commit": need("FOOD_PIPELINE_COMMIT"),
    }


def summarize(products: list[dict], stubs: list[dict]) -> dict:
    tiers = collections.Counter(p["tier"] for p in products)
    big7 = collections.Counter()
    rclass = collections.Counter()
    brands = collections.Counter()
    brands3 = collections.Counter()
    qlow = ml = german = grouped = 0
    for p in products:
        if all(p[c] is not None for c in ("fat_dg", "sat_fat_dg", "carbs_dg", "sugars_dg", "protein_dg", "salt_mg")):
            big7[p["tier"]] += 1
        if p["rclass"]:
            rclass[f"{p['rclass']}|{p['tier']}"] += 1
        if p["brand"]:
            brands[p["brand"]] += 1
            if p["tier"] == 3:
                brands3[norm(p["brand"])] += 1
        qlow += p["q"] < 50
        ml += p["basis"] == 1
        german += p["name_lang"] == "de"
        grouped += p.get("grp") is not None
    for s in stubs:
        if s["rclass"]:
            rclass[f"{s['rclass']}|stub"] += 1
    return {
        "rows_by_tier": {str(k): tiers[k] for k in sorted(tiers)},
        "stubs": len(stubs),
        "big7_share_by_tier": {str(k): round(big7[k] / tiers[k], 4) for k in sorted(tiers)},
        "restricted": dict(sorted(rclass.items())),
        "ean8_2": sum(v for k, v in rclass.items() if k.startswith("ean8_2|") and not k.endswith("|stub")),
        "q_below_50": qlow,
        "basis_ml": ml,
        "german_name": german,
        "rows_in_groups": grouped,
        "top_brands": brands.most_common(40),
        "top_brands_tier3": brands3.most_common(30),
    }


def write_report(rep_dir: Path, info: dict) -> None:
    s, b = info["summary"], info["build"]
    src = info["source"]
    lines = [
        "## off_at – Open Food Facts (Österreich)",
        "",
        f"- Paket `{info['file']}`: **{info['bytes']:,} Bytes** ({info['bytes'] / 1e6:.2f} MB, Budget 15 MB), "
        f"{info['rows']:,} Produkte + {s['stubs']:,} Barcode-Stubs, {info['bytes'] / max(1, info['rows'] + s['stubs']):.0f} Bytes je Zeile",
        f"- Quelle: Hugging Face `{src.get('hf_repo')}` Commit `{src.get('hf_sha')}`, `{src.get('file')}` "
        f"{src.get('bytes', 0):,} Bytes, sha256 `{str(src.get('sha256'))[:16]}…`; jüngste Änderung {info['fresh_iso']} "
        f"({info['fresh'].get('source_rows', 0):,} Produkte im Export)",
        f"- Suchregel `{RULE}`, `search_text` mit {info['heads']} Wortköpfen aus `shared/heads.txt`"
        + (" (**Datei fehlt** – ohne Wortköpfe gebaut)" if info["heads"] == 0 else ""),
        "",
        "### Zeilen je Stufe",
        "",
        "| Stufe | Auswahl (roh) | im Paket | EU-„Big 7“ vollständig |",
        "|---|---:|---:|---:|",
    ]
    sel = info["stage"]["selection_by_base_tier"]
    for t in ("1", "2", "3"):
        lines.append(f"| {t} | {sel.get(t, 0):,} | {s['rows_by_tier'].get(t, 0):,} | {s['big7_share_by_tier'].get(t, 0) * 100:.1f} % |")
    lines.append(f"| Stubs (Stufe 1/2 ohne brauchbare Nährwerte) | | {s['stubs']:,} | |")
    lines += [
        "",
        f"Stufe 3 gekürzt (Budget): {b['trimmed3']:,} Zeilen nach aufsteigendem (pop, q, Vollständigkeit, Beliebtheit) entfernt; "
        f"{b['builds']} Probe-Builds" + (f"; Stufen 1+2 allein {b['base_bytes']:,} Bytes" if b.get("base_bytes") else "") + ".",
        "",
        "### Verworfen / Stub (Gründe)",
        "",
        "| Grund | Zeilen |",
        "|---|---:|",
    ]
    for k, v in info["stage"]["drops"].items():
        lines.append(f"| {k} | {v:,} |")
    d = info["dedup"]
    lines += [
        "",
        "### Dubletten",
        "",
        f"- GTIN-14-Schlüssel mit mehreren OFF-Einträgen: {d['keys_with_collisions']:,} (verworfen: {d['rows_dropped']:,}; "
        f"davon Produkt gegen Produkt {d['product_collisions']:,}; Stufe vom besseren Eintrag übernommen: {d['tier_raised']:,})",
        f"- UPC-E: {d['upce_keys']:,} Schlüssel aus 8-stelligen UPC-E-Codes (unter dem erweiterten GTIN abgelegt), "
        f"davon {d['upce_pairs']:,} Doppeleinträge 8-stellig + erweitert (Gewinner nach q, Änderung, Scans)",
        f"- Beinahe-Dubletten (`grp`, gleicher Name/Marke/kcal/Menge): {s['rows_in_groups']:,} Zeilen in Gruppen",
        "",
        "### Codes mit eingeschränktem Präfix (Gate 11)",
        "",
        "| Klasse | Stufe | Zeilen |",
        "|---|---|---:|",
    ]
    for k, v in s["restricted"].items():
        cls, tier = k.split("|")
        lines.append(f"| {cls} | {tier} | {v:,} |")
    lines += [
        "",
        "### Merkmale",
        "",
        f"- q < 50 („Daten prüfen“): {s['q_below_50']:,} · je 100 ml: {s['basis_ml']:,} · deutscher Name: {s['german_name']:,}",
        "- Flags: " + ", ".join(f"{k} {v:,}" for k, v in info["stage"]["flags"].items())
        + " (bit0 kJ, bit1 Atwater, bit2 zubereitet, bit3 je Portion, bit4 Warnung, bit5 kJ als kcal, bit6 Name nicht deutsch)",
        "- Werte mit Schätzungs-Nachkommastellen (Schema ≥ 1003, Quelle der Werte nicht im Export; "
        "Stufe 1/2 behalten mit Warnbit, Stufe 3 verworfen): "
        + (", ".join(f"Stufe {k} {v:,}" for k, v in info["stage"]["estimate_like_by_tier"].items()) or "keine")
        + f"; Stufe 3 verworfen {info['stage']['drops'].get('tier3_estimate_like', 0):,}",
        "",
        "### Häufigste Marken",
        "",
        ", ".join(f"{name} ({n})" for name, n in s["top_brands"][:25]),
        "",
        "Stufe 3 (normalisiert): " + ", ".join(f"{name} ({n})" for name, n in s["top_brands_tier3"][:25]),
        "",
        "Stufe 3 verworfen als Eigenmarke einer Kette ohne Filialen in Österreich: "
        + (", ".join(f"{name} ({n})" for name, n in info["stage"]["foreign_brands_top"][:20]) or "keine"),
        "",
        "### Laufzeit",
        "",
        "| Schritt | s | Spitzen-RSS MB | frei GB |",
        "|---|---:|---:|---:|",
    ]
    for e in info["steps"]:
        lines.append(f"| {e['step']} | {e['seconds']} | {e['peak_rss_mb']} | {e['disk_free_gb']} |")
    lines += ["", "Produktdaten: © Open Food Facts-Mitwirkende · Lizenz: ODbL 1.0 (Inhalte DbCL 1.0).", ""]
    (rep_dir / "REPORT-part.md").write_text("\n".join(lines), encoding="utf-8")


def write_sample(rep_dir: Path, pack_path: Path, n: int = 30) -> None:
    con = sqlite3.connect(f"file:{pack_path}?mode=ro&immutable=1", uri=True)
    try:
        ids = [r[0] for r in con.execute("SELECT gtin FROM product ORDER BY gtin")]
        rnd = random.Random(20261220)
        pick = sorted(rnd.sample(ids, min(n, len(ids))))
        cols = [c[1] for c in con.execute("PRAGMA table_info(product)")]
        out = ["\t".join(cols)]
        for g in pick:
            r = con.execute("SELECT * FROM product WHERE gtin = ?", (g,)).fetchone()
            out.append("\t".join("" if v is None else str(v) for v in r))
    finally:
        con.close()
    (rep_dir / "sample.tsv").write_text("\n".join(out) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--in", dest="src", required=True, help="food.parquet (fetch_off.py)")
    ap.add_argument("--source", required=True, help="source.json (fetch_off.py)")
    ap.add_argument("--duckdb", required=True, help="DuckDB-Datei im Arbeitsverzeichnis")
    ap.add_argument("--out", required=True, help="dist/")
    ap.add_argument("--report-dir", default="out/off_at")
    ap.add_argument("--heads", default=str(FOOD_DATA / "shared" / "heads.txt"))
    ap.add_argument("--budget-bytes", type=int, default=packmod.BUDGET_BYTES)
    a = ap.parse_args(argv)
    env = env_values(a)
    contract = json.loads((FOOD_DATA / "schema" / "contract.json").read_text(encoding="utf-8"))
    src = Path(a.src)
    duck_path = Path(a.duckdb)
    work = duck_path.parent
    work.mkdir(parents=True, exist_ok=True)
    out = Path(a.out)
    rep = Path(a.report_dir)
    rep.mkdir(parents=True, exist_ok=True)
    source = json.loads(Path(a.source).read_text(encoding="utf-8"))
    steps = Steps(work)

    con, threads, mem = duck_connect(duck_path, work)
    rows_path = work / "off_rows.parquet"
    extract(con, src, rows_path)
    steps.done("extract", rows_parquet_mb=round(rows_path.stat().st_size / 1e6, 1))
    fresh = freshness(con, src)
    steps.done("freshness", **fresh)
    diag = diagnostics(con, rows_path)
    (rep / "diagnostics.json").write_text(json.dumps(diag, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    con.close()
    steps.done("diagnostics")

    heads = load_heads(Path(a.heads))
    if not heads:
        print(f"Hinweis: {a.heads} fehlt oder ist leer – search_text ohne Wortköpfe", flush=True)
    brands = brand_counts(rows_path)
    steps.done("pass1_brands", tier12_brands=len(brands))
    ctx = rowmod.Context(tier12_brands=brands, heads=heads, ref_time=fresh.get("max_last_modified_t"))
    stage_path = work / "off_stage.sqlite"
    stage_stats = stage(rows_path, stage_path, ctx)
    steps.done("pass2_rows", rows=stage_stats["rows_read"])
    products, stubs, dd = dedup(stage_path)
    steps.done("dedup", products=len(products), stubs=len(stubs))

    pack_path = out / f"off_at-{env['date']}.sqlite"
    base = [p for p in products if p["tier"] in (1, 2)]
    tier3 = [p for p in products if p["tier"] == 3]
    res = packmod.fit(
        pack_path,
        base,
        tier3,
        stubs,
        lambda prods, sts: build_meta(env, source, fresh, prods, sts, contract),
        rowmod.hash64,
        budget=a.budget_bytes,
    )
    final = res.pop("products")
    steps.done("pack", bytes=res["bytes"], builds=res["builds"])

    summary = summarize(final, stubs)
    info = {
        "file": pack_path.name,
        "bytes": res["bytes"],
        "rows": len(final),
        "source": source,
        "fresh": fresh,
        "fresh_iso": iso(fresh.get("max_last_modified_t")),
        "heads": len(heads),
        "duckdb": {"threads": threads, "memory_limit": mem},
        "stage": stage_stats,
        "dedup": dd,
        "build": res,
        "summary": summary,
        "steps": steps.items,
    }
    (rep / "build.json").write_text(json.dumps(info, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    write_report(rep, info)
    write_sample(rep, pack_path)
    print(json.dumps({k: info[k] for k in ("file", "bytes", "rows")} | {"rows_by_tier": summary["rows_by_tier"], "stubs": summary["stubs"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
