#!/usr/bin/env python3
"""Probe P1 = schema probe S0 (PLAN 5.4a): facts about the pinned Open Food Facts Parquet export.

    python -I food-data/pipeline/probes/off_schema.py --work "$WORK" --out probe-out/p1 [--parquet FILE]

1. Resolves the current commit of the Hugging Face dataset `openfoodfacts/product-database` and the
   size of `food.parquet` (HF API), downloads it resumably with curl (never through DuckDB httpfs:
   HF answers 429 after ~130 s) and checks the byte size. `--parquet` skips the download (tests).
2. Runs the S0 queries with DuckDB (threads/memory from DUCK_THREADS/DUCK_MEM), each one timed:
   DESCRIBE; exact shape of `nutriments` (and `nutrition` if present); `stores_tags`; row counts for
   en:austria / en:germany / Austrian GS1 prefixes; share of AT/DE products with schema_version >= 1003;
   codes per length (8/12/13/14); 8-digit codes starting with 0 or 2 and 13-digit codes with
   prefixes 02x/04x/20-29, each with the share that has a name and energy; the 30 most frequent
   data_quality_errors_tags; freshness (max last_modified_t); peak RSS, disk use and wall time per step.
3. Writes probe.md (German summary, tables) and probe.json (all raw numbers).

Every query is isolated: a failing query is recorded with its error and the probe continues, so one
wrong guess about the schema does not hide all other facts.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import resource
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HF_REPO = "openfoodfacts/product-database"
HF_API = f"https://huggingface.co/api/datasets/{HF_REPO}"
UA = "TrainHard-food-data-probe (https://github.com/Weijulian/trainhard-web/issues)"


def hf_json(url: str) -> object:
    headers = {"User-Agent": UA}
    if os.environ.get("HF_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['HF_TOKEN']}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
        return json.loads(r.read())


def resolve_source() -> dict:
    info = hf_json(f"{HF_API}?blobs=true")
    sha = info["sha"]
    files = [{"path": s["rfilename"], "size": s.get("size"), "lfs_sha256": (s.get("lfs") or {}).get("sha256")} for s in info.get("siblings", [])]
    food = [f for f in files if f["path"].rsplit("/", 1)[-1] == "food.parquet"]
    if not food:
        raise SystemExit(f"food.parquet nicht im Datensatz gefunden: {[f['path'] for f in files]}")
    return {"hf_sha": sha, "last_modified": info.get("lastModified"), "file": food[0], "siblings": files}


def download(src: dict, dest: Path) -> dict:
    url = f"https://huggingface.co/datasets/{HF_REPO}/resolve/{src['hf_sha']}/{src['file']['path']}"
    cmd = ["curl", "-fL", "-C", "-", "--retry", "8", "--retry-all-errors", "--retry-delay", "15", "-sS", "-A", UA, "-o", str(dest), url]
    if os.environ.get("HF_TOKEN"):
        cmd[1:1] = ["-H", f"Authorization: Bearer {os.environ['HF_TOKEN']}"]
    t0 = time.monotonic()
    subprocess.run(cmd, check=True)
    size = dest.stat().st_size
    ok = src["file"]["size"] in (None, size)
    return {"url": url, "seconds": round(time.monotonic() - t0, 1), "bytes": size, "expected_bytes": src["file"]["size"], "size_ok": ok}


class Probe:
    def __init__(self, con, src: str, work: Path):
        self.con = con
        self.src = src
        self.work = work
        self.steps: list[dict] = []
        self.results: dict = {}

    def q(self, name: str, sql: str, rows: bool = True):
        t0 = time.monotonic()
        entry: dict = {"step": name}
        try:
            cur = self.con.execute(sql.replace("{src}", f"read_parquet('{self.src}')"))
            cols = [d[0] for d in cur.description] if cur.description else []
            data = cur.fetchall()
            res = [dict(zip(cols, [_plain(v) for v in r])) for r in data] if rows else data
            self.results[name] = res
            entry["ok"] = True
        except Exception as e:  # noqa: BLE001 - record and continue
            self.results[name] = {"error": f"{type(e).__name__}: {e}"}
            entry["ok"] = False
            entry["error"] = f"{type(e).__name__}: {str(e)[:300]}"
            res = None
        entry["seconds"] = round(time.monotonic() - t0, 2)
        entry["peak_rss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
        du = shutil.disk_usage(self.work)
        entry["disk_used_gb"] = round((du.total - du.free) / 1e9, 2)
        entry["disk_free_gb"] = round(du.free / 1e9, 2)
        self.steps.append(entry)
        print(f"{name:40} {'ok ' if entry['ok'] else 'ERR'} {entry['seconds']:>8} s  rss {entry['peak_rss_mb']} MB  {entry.get('error', '')}", flush=True)
        return res


def _plain(v):
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, bytes):
        return v.decode("utf-8", "replace")
    return v


def run_queries(p: Probe) -> None:
    desc = p.q("describe", "DESCRIBE SELECT * FROM {src}")
    cols = {r["column_name"]: r["column_type"] for r in (desc or [])}
    p.results["columns"] = cols
    has = cols.__contains__
    p.q("total_rows", "SELECT count(*) AS n FROM {src}")
    if has("last_modified_t"):
        p.q("freshness", "SELECT to_timestamp(max(last_modified_t)) AS max_last_modified, to_timestamp(min(last_modified_t)) AS min_last_modified FROM {src}")

    # nutriments shape
    for c in ("nutriments", "nutrition", "product_name", "countries_tags", "stores_tags", "data_quality_errors_tags", "schema_version", "obsolete", "code"):
        p.results.setdefault("types", {})[c] = cols.get(c)

    aten = "list_has_any(countries_tags, ['en:austria','en:germany'])" if has("countries_tags") else "false"
    at_gs1 = "(regexp_full_match(code, '0?9[01][0-9]{11}') OR regexp_full_match(code, '9[01][0-9]{6}'))"
    pn_t = cols.get("product_name", "")
    if pn_t.endswith("[]") and "STRUCT" in pn_t:
        name_ok = "(len(list_filter(product_name, lambda x: nullif(trim(x.text), '') IS NOT NULL)) > 0)"
    elif pn_t.startswith("VARCHAR"):
        name_ok = "(nullif(trim(product_name), '') IS NOT NULL)"
    else:
        name_ok = "(product_name IS NOT NULL)"
    nutr_t = cols.get("nutriments", "")
    if nutr_t.endswith("[]") and "STRUCT" in nutr_t:
        energy_ok = (
            "(len(list_filter(nutriments, lambda x: x.name IN ('energy-kcal','energy-kj','energy') "
            "AND x.\"100g\" IS NOT NULL)) > 0)"
        )
        p.q(
            "nutriment_names_atde",
            "SELECT n.name AS name, count(*) AS rows FROM (SELECT unnest(nutriments) AS n FROM {src} WHERE " + aten + ") GROUP BY 1 ORDER BY 2 DESC LIMIT 80",
        )
        p.q(
            "nutriment_struct_sample",
            "SELECT code, nutriments FROM {src} WHERE list_has_any(countries_tags, ['en:austria']) AND len(nutriments) > 5 LIMIT 3",
        )
    else:
        energy_ok = "(nutriments IS NOT NULL)"
    if has("nutrition"):
        p.q("nutrition_sample", "SELECT code, nutrition FROM {src} WHERE nutrition IS NOT NULL AND " + aten + " LIMIT 3")
        p.q("nutrition_filled_atde", "SELECT count(*) FILTER (WHERE nutrition IS NOT NULL) AS with_nutrition, count(*) AS rows FROM {src} WHERE " + aten)
    if has("product_name"):
        p.q("product_name_sample", "SELECT code, product_name FROM {src} WHERE list_has_any(countries_tags, ['en:austria']) LIMIT 3")

    p.q(
        "countries",
        f"""SELECT count(*) FILTER (WHERE list_has_any(countries_tags, ['en:austria'])) AS austria,
                  count(*) FILTER (WHERE list_has_any(countries_tags, ['en:germany'])) AS germany,
                  count(*) FILTER (WHERE list_has_any(countries_tags, ['en:austria']) AND list_has_any(countries_tags, ['en:germany'])) AS both,
                  count(*) FILTER (WHERE {at_gs1}) AS at_gs1_prefix,
                  count(*) FILTER (WHERE {at_gs1} AND NOT list_has_any(countries_tags, ['en:austria'])) AS at_gs1_not_tagged_at,
                  count(*) FILTER (WHERE {aten} OR {at_gs1}) AS selection_rows
           FROM {{src}}""",
    )
    if has("obsolete"):
        p.q("obsolete_atde", f"SELECT count(*) FILTER (WHERE coalesce(obsolete, false)) AS obsolete, count(*) AS rows FROM {{src}} WHERE {aten}")
    if has("schema_version"):
        p.q(
            "schema_version_atde",
            f"SELECT schema_version, count(*) AS rows FROM {{src}} WHERE {aten} GROUP BY 1 ORDER BY 2 DESC",
        )
        p.q(
            "schema_ge_1003_share_atde",
            f"SELECT count(*) FILTER (WHERE TRY_CAST(schema_version AS INTEGER) >= 1003) AS ge_1003, count(*) AS rows FROM {{src}} WHERE {aten}",
        )
    if has("stores_tags"):
        p.q(
            "stores_tags_fill_atde",
            f"SELECT count(*) FILTER (WHERE stores_tags IS NOT NULL AND len(stores_tags) > 0) AS with_stores, count(*) AS rows FROM {{src}} WHERE {aten}",
        )
        p.q(
            "stores_top_at",
            "SELECT s AS store, count(*) AS rows FROM (SELECT unnest(stores_tags) AS s FROM {src} WHERE list_has_any(countries_tags, ['en:austria'])) GROUP BY 1 ORDER BY 2 DESC LIMIT 30",
        )
    p.q(
        "code_lengths_atde",
        f"""SELECT length(code) AS len, count(*) AS rows,
                  count(*) FILTER (WHERE {name_ok} AND {energy_ok}) AS with_name_energy
           FROM {{src}} WHERE {aten} GROUP BY 1 ORDER BY 1""",
    )
    p.q(
        "restricted_prefixes_atde",
        f"""SELECT CASE
                     WHEN length(code) = 8 AND code LIKE '0%' THEN 'ean8_0'
                     WHEN length(code) = 8 AND code LIKE '2%' THEN 'ean8_2'
                     WHEN length(code) = 13 AND code LIKE '02%' THEN 'ean13_02x'
                     WHEN length(code) = 13 AND code LIKE '04%' THEN 'ean13_04x'
                     WHEN length(code) = 13 AND substr(code, 1, 1) = '2' THEN 'ean13_20_29'
                   END AS class,
                   count(*) AS rows,
                   count(*) FILTER (WHERE {name_ok} AND {energy_ok}) AS with_name_energy,
                   count(*) FILTER (WHERE list_has_any(countries_tags, ['en:austria'])) AS austria
            FROM {{src}} WHERE {aten}
              AND ((length(code) = 8 AND (code LIKE '0%' OR code LIKE '2%'))
                   OR (length(code) = 13 AND (code LIKE '02%' OR code LIKE '04%' OR substr(code, 1, 1) = '2')))
            GROUP BY 1 ORDER BY 1""",
    )
    if has("data_quality_errors_tags"):
        p.q(
            "quality_errors_top30_atde",
            f"SELECT t AS tag, count(*) AS rows FROM (SELECT unnest(data_quality_errors_tags) AS t FROM {{src}} WHERE {aten}) GROUP BY 1 ORDER BY 2 DESC LIMIT 30",
        )
    if has("unique_scans_n"):
        p.q("scans_atde", f"SELECT count(*) FILTER (WHERE unique_scans_n > 0) AS scanned, max(unique_scans_n) AS max_scans, count(*) AS rows FROM {{src}} WHERE {aten}")


def fmt_table(rows) -> list[str]:
    if not isinstance(rows, list) or not rows:
        return [f"`{rows}`"] if rows else ["(leer)"]
    keys = list(rows[0].keys())
    out = ["| " + " | ".join(keys) + " |", "|" + "---|" * len(keys)]
    for r in rows[:40]:
        out.append("| " + " | ".join(str(r.get(k))[:160].replace("|", "\\|").replace("\n", " ") for k in keys) + " |")
    return out


def write_report(out: Path, meta: dict, p: Probe) -> None:
    md = ["# P1 / S0 – Schema-Probe des Open-Food-Facts-Exports", ""]
    md.append(f"- Quelle: Hugging Face `{HF_REPO}` Commit `{meta.get('source', {}).get('hf_sha')}` (lastModified {meta.get('source', {}).get('last_modified')})")
    if meta.get("download"):
        d = meta["download"]
        md.append(f"- Download: {d['bytes']} Bytes in {d['seconds']} s (erwartet {d['expected_bytes']}, {'ok' if d['size_ok'] else 'ABWEICHUNG'})")
    md.append(f"- DuckDB {meta.get('duckdb')} · threads {meta.get('threads')} · memory_limit {meta.get('memory_limit')} · Python {meta.get('python')}")
    md.append(f"- Gesamtzeit {meta.get('total_seconds')} s · Spitzen-RSS {meta.get('peak_rss_mb')} MB")
    md += ["", "## Schritte (Zeit, RSS, Platten)", ""] + fmt_table(p.steps)
    md += ["", "## Spalten (DESCRIBE)", "", "| Spalte | Typ |", "|---|---|"]
    for k, v in (p.results.get("columns") or {}).items():
        md.append(f"| {k} | `{v[:300]}` |")
    for name, rows in p.results.items():
        if name in ("columns", "describe", "types"):
            continue
        md += ["", f"## {name}", ""] + fmt_table(rows)
    if meta.get("source", {}).get("siblings"):
        md += ["", "## Dateien im Datensatz", ""] + fmt_table(meta["source"]["siblings"])
    md += ["", "Daten: © Open Food Facts-Mitwirkende, ODbL 1.0."]
    (out / "probe.md").write_text("\n".join(md) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--parquet", help="vorhandene Parquet-Datei (ohne Download)")
    a = ap.parse_args(argv)
    import duckdb  # only needed here; the module stays importable for tests without duckdb

    work, out = Path(a.work), Path(a.out)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    meta: dict = {"python": sys.version.split()[0], "duckdb": duckdb.__version__}
    if a.parquet:
        src = Path(a.parquet)
        meta["source"] = {"hf_sha": None, "file": {"path": src.name, "size": src.stat().st_size}}
    else:
        meta["source"] = resolve_source()
        print(json.dumps({k: v for k, v in meta["source"].items() if k != "siblings"}, indent=2), flush=True)
        src = work / "food.parquet"
        meta["download"] = download(meta["source"], src)
        print(json.dumps(meta["download"], indent=2), flush=True)
        if not meta["download"]["size_ok"]:
            print("Größe stimmt nicht mit der HF-API überein", file=sys.stderr)
    threads = int(os.environ.get("DUCK_THREADS", "4"))
    mem = os.environ.get("DUCK_MEM", "10GB")
    meta.update({"threads": threads, "memory_limit": mem})
    con = duckdb.connect(str(work / "probe.duckdb"))
    con.execute(f"SET threads = {threads}")
    con.execute(f"SET memory_limit = '{mem}'")
    con.execute(f"SET temp_directory = '{work / 'duck'}'")
    con.execute("SET preserve_insertion_order = false")
    p = Probe(con, str(src), work)
    run_queries(p)
    meta["total_seconds"] = round(time.monotonic() - t0, 1)
    meta["peak_rss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    (out / "probe.json").write_text(json.dumps({"meta": meta, "steps": p.steps, "results": p.results}, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    write_report(out, meta, p)
    failed = [s["step"] for s in p.steps if not s["ok"]]
    print(f"fertig in {meta['total_seconds']} s; fehlgeschlagene Abfragen: {failed or 'keine'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
