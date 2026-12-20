#!/usr/bin/env python3
"""Basis pack builder (B3) – DISCOVERY STAGE.

This first version only downloads the official BLS 4.0 file (pinned sha256), prints its column
layout and a full extract into the job log (base64 tar.gz) and stops with exit code 3, so nothing
can be published. The real builder replaces it.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import io
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from basis import bls_source, inspect_log  # noqa: E402

FOOD_DATA = HERE.parents[1]


def dump_workbook(data: bytes, out: Path, stem: str) -> None:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    for ws in wb.worksheets:
        name = f"{stem}__{ws.title}".replace("/", "_").replace(" ", "_")
        with gzip.open(out / f"{name}.tsv.gz", "wt", encoding="utf-8", newline="") as f:
            w = csv.writer(f, delimiter="\t", lineterminator="\n")
            n = 0
            for row in ws.iter_rows(values_only=True):
                w.writerow(["" if c is None else repr(c) if isinstance(c, float) else str(c) for c in row])
                n += 1
        print(f"{stem}/{ws.title}: {n} Zeilen")
    wb.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--work", default=os.environ.get("RUNNER_TEMP", "work") + "/basis")
    a = ap.parse_args(argv)
    sha = bls_source.pinned_sha256(FOOD_DATA / "basis" / "bls" / "SOURCE.md")
    files = bls_source.fetch(Path(a.work), sha)
    print(f"BLS: {files.download_url} sha256 {files.zip_sha256}")
    insp = Path(a.work) / "inspect"
    insp.mkdir(parents=True, exist_ok=True)
    (insp / "page_licence.txt").write_text(files.page_licence_text + "\n", encoding="utf-8")
    dump_workbook(files.components_xlsx, insp, "components")
    dump_workbook(files.data_xlsx, insp, "daten")
    inspect_log.print_folder(insp)
    print("::error::Entdeckungslauf: der Basis-Build ist noch nicht fertig (B3) – nichts gebaut.")
    return 3


if __name__ == "__main__":
    sys.exit(main())
