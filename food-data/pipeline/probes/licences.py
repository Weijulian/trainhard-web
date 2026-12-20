#!/usr/bin/env python3
"""Fetches the official licence texts once (ODbL 1.0, CC BY 4.0) so they can be committed verbatim
as food-data/ODbL-1.0.txt and food-data/CC-BY-4.0.txt. Records source URL, HTTP status and SHA-256.

    python -I food-data/pipeline/probes/licences.py --out probe-out/licences
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

UA = "TrainHard-food-data-probe (https://github.com/Weijulian/trainhard-web/issues)"
SOURCES = {
    "ODbL-1.0.txt": [
        "https://opendatacommons.org/licenses/odbl/odbl-10.txt",
        "https://opendatacommons.org/files/2018/02/odbl-10.txt",
        "https://raw.githubusercontent.com/spdx/license-list-data/main/text/ODbL-1.0.txt",
    ],
    "CC-BY-4.0.txt": [
        "https://creativecommons.org/licenses/by/4.0/legalcode.txt",
        "https://raw.githubusercontent.com/spdx/license-list-data/main/text/CC-BY-4.0.txt",
    ],
    "DbCL-1.0.txt": [
        "https://opendatacommons.org/licenses/dbcl/dbcl-10.txt",
        "https://opendatacommons.org/files/2018/02/dbcl-10.txt",
        "https://raw.githubusercontent.com/spdx/license-list-data/main/text/DbCL-1.0.txt",
    ],
}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    report = {}
    for name, urls in SOURCES.items():
        report[name] = []
        for i, url in enumerate(urls):
            entry = {"url": url}
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=60) as r:
                    body = r.read()
                    entry.update({"status": r.status, "final_url": r.geturl(), "content_type": r.headers.get("content-type"), "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest(), "head": body[:100].decode("utf-8", "replace")})
                    stem = name.rsplit(".", 1)[0]
                    (out / f"{stem}.source{i}.txt").write_bytes(body)
                    entry["saved_as"] = f"{stem}.source{i}.txt"
            except urllib.error.HTTPError as e:
                entry.update({"status": e.code})
            except Exception as e:  # noqa: BLE001
                entry.update({"error": f"{type(e).__name__}: {e}"})
            report[name].append(entry)
            print(json.dumps(entry, ensure_ascii=False), flush=True)
    (out / "licences.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
