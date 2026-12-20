#!/usr/bin/env python3
"""Tiny, clearly labelled TEST pack for checking the publishing path (PLAN-WEB 9.1 B1).

Builds `basis-0.0.1-test.<YYYYMMDD>[.<serial>].sqlite` from the frozen contract
`food-data/schema/basis.sql` with three invented rows („TEST …“, no real food, no BLS or Open Food Facts data), `meta.pack_kind =
'fixture'`, licence CC BY 4.0 (own invented content). Every app version that reads the manifest
treats it like any schema-1.0 basis pack, so the real `basis` build (B3) replaces it: a release
never carries a fixture pack along (manifest.py) and the publisher drops the previous fixture file
as soon as a real pack of the same id is published.

Build rules of the contract: rows in key order, page_size 4096, journal_mode DELETE, VACUUM,
deterministic (same arguments -> byte-identical file). A published pack file is immutable (manifest.py
refuses the same name or version with other bytes), so the workflow passes `--serial <run>.<attempt>`
and every TEST publish gets its own file name and version.

    python -I food-data/pipeline/testpack.py --out dist/ --date 2026-12-20 \
        --built-at 2026-12-20T19:00:00Z --release-url https://github.com/<repo>/releases/tag/daten-2026-12-20-test1 \
        --pipeline-repo https://github.com/<repo> --pipeline-commit <sha> --serial 12.1
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCHEMA_DIR = HERE.parent / "schema"

#: (rowid, id, name, name_long, grp, basis 0=g/1=ml, density, kcal, fat, sat_fat, carbs, sugars, fiber, protein, salt, search_text)
ROWS = (
    (1, "TEST01", "TEST Apfel", "TEST Apfel – Testeintrag, kein echtes Lebensmittel", "TEST", 0, None, 52.0, 0.2, 0.0, 11.4, 10.3, 2.0, 0.3, 0.0,
     "test apfel testeintrag kein echtes lebensmittel"),
    (2, "TEST02", "TEST Milch", "TEST Milch – Testeintrag, kein echtes Lebensmittel", "TEST", 1, 1.03, 64.0, 3.5, 2.2, 4.8, 4.8, 0.0, 3.3, 0.1,
     "test milch testeintrag kein echtes lebensmittel"),
    (3, "TEST03", "TEST Semmel", "TEST Semmel – Testeintrag, kein echtes Lebensmittel", "TEST", 0, None, 270.0, 1.5, 0.3, 54.0, 2.5, 3.0, 9.0, 1.3,
     "test semmel testeintrag kein echtes lebensmittel brotchen"),
)
ATTRIBUTION = "TEST: erfundene Testdaten, keine echten Lebensmittel (CC BY 4.0)"
LICENCE_URL = "https://creativecommons.org/licenses/by/4.0/"
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SERIAL_RE = re.compile(r"^[0-9A-Za-z]+(\.[0-9A-Za-z]+)*$")
ISO_Z = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def version_for(date: str, serial: str | None = None) -> str:
    return f"0.0.1-test.{date.replace('-', '')}" + (f".{serial}" if serial else "")


def build(
    out: Path, date: str, built_at: str, release_url: str, pipeline_repo: str, pipeline_commit: str, serial: str | None = None
) -> Path:
    if not DATE_RE.match(date) or not ISO_Z.match(built_at):
        raise ValueError("date YYYY-MM-DD und built_at YYYY-MM-DDTHH:MM:SSZ erwartet")
    if serial is not None and not SERIAL_RE.match(serial):
        raise ValueError("serial: nur Buchstaben, Ziffern und Punkte (z. B. 12.1)")
    contract = json.loads((SCHEMA_DIR / "contract.json").read_text(encoding="utf-8"))
    ddl = (SCHEMA_DIR / "basis.sql").read_text(encoding="utf-8")
    version = version_for(date, serial)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"basis-{version}.sqlite"
    for p in (path, path.with_name(path.name + "-journal")):
        p.unlink(missing_ok=True)
    con = sqlite3.connect(path, isolation_level=None)
    try:
        con.execute("PRAGMA page_size = 4096")
        con.execute("PRAGMA journal_mode = DELETE")
        con.executescript(ddl)
        con.execute("BEGIN")
        con.execute(
            "INSERT INTO source (id, name, version, licence, licence_url, attribution_de, changes_de) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("test", "TEST – erfundene Testdaten", "1", "CC-BY-4.0", LICENCE_URL, ATTRIBUTION, "nur zum Prüfen der Veröffentlichung"),
        )
        for r in ROWS:
            con.execute(
                "INSERT INTO food (rowid, id, name, name_long, grp, state, basis, density, kcal, fat, sat_fat, carbs, sugars, fiber,"
                " protein, salt, alcohol, micro_json, rank, source_id, search_text)"
                " VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL, 0, 'test', ?)",
                r,
            )
        con.execute("INSERT INTO portion (food_id, key, label, qty, is_default, source_id) VALUES ('TEST01', 'stueck', '1 Stück', 150, 1, 'test')")
        con.execute("INSERT INTO portion (food_id, key, label, qty, is_default, source_id) VALUES ('TEST03', 'stueck', '1 Stück', 50, 1, 'test')")
        meta = {
            "schema_version": f"{contract['schema_major']}.0",
            "pack_id": "basis",
            "data_version": version,
            "built_at": built_at,
            "licence": "CC-BY-4.0",
            "licence_url": LICENCE_URL,
            "attribution_de": ATTRIBUTION,
            "source": "TEST (erfundene Testdaten)",
            "source_url": f"{pipeline_repo}/blob/pipeline/food-data/pipeline/testpack.py",
            "release_url": release_url,
            "pipeline_repo": pipeline_repo,
            "pipeline_commit": pipeline_commit,
            "rows": str(len(ROWS)),
            "search_rule": contract["search_rule"],
            "pack_kind": "fixture",
        }
        for k in sorted(meta):
            con.execute("INSERT INTO meta (key, value) VALUES (?, ?)", (k, meta[k]))
        con.execute("COMMIT")
        con.execute("VACUUM")
        mode = con.execute("PRAGMA journal_mode").fetchone()[0]
        if str(mode).lower() != "delete":
            raise RuntimeError(f"journal_mode {mode}")
    finally:
        con.close()
    return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--date", required=True, help="Datum des Testpakets (YYYY-MM-DD)")
    ap.add_argument("--built-at", required=True)
    ap.add_argument("--release-url", required=True)
    ap.add_argument("--pipeline-repo", required=True)
    ap.add_argument("--pipeline-commit", required=True)
    ap.add_argument("--serial", help="eigene Kennung pro Lauf (z. B. <run>.<attempt>), damit jeder TEST-Stand eine neue Datei/Version hat")
    a = ap.parse_args(argv)
    path = build(Path(a.out), a.date, a.built_at, a.release_url, a.pipeline_repo, a.pipeline_commit, a.serial)
    print(f"Testpaket {path} ({path.stat().st_size} Bytes, {len(ROWS)} Zeilen)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
