#!/usr/bin/env python3
"""Downloads the pinned Open Food Facts Parquet export (PLAN 5.5 „Pinned input", PLAN-WEB 6.3).

    python -I food-data/pipeline/off/fetch_off.py --out "$WORK/food.parquet" --meta "$WORK/source.json" [--revision <sha>]

1. Resolves the dataset commit of `openfoodfacts/product-database` on Hugging Face (or takes
   `--revision`) and the size + LFS sha256 of `food.parquet` at that commit (HF API).
2. Downloads `…/resolve/<sha>/food.parquet` with curl, resumable (`-C -`, 8 retries); never through
   DuckDB httpfs (HF answers 429 after ~130 s). `HF_TOKEN` is sent only if the optional secret is set.
3. Verifies the byte size and the sha256 against the HF API, writes `source.json`
   `{hf_repo, hf_sha, hf_last_modified, file, bytes, sha256, url, downloaded_at, seconds}`.
   The newest `last_modified_t` of the data is measured by build_off_pack.py (gate 1).

Source: Open Food Facts (ODbL 1.0, contents DbCL 1.0) – no other source is downloaded.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HF_REPO = "openfoodfacts/product-database"
HF_API = f"https://huggingface.co/api/datasets/{HF_REPO}"
FILE = "food.parquet"
UA = "TrainHard-food-data (https://github.com/Weijulian/trainhard-web/issues)"


def _headers() -> dict[str, str]:
    h = {"User-Agent": UA}
    if os.environ.get("HF_TOKEN"):
        h["Authorization"] = f"Bearer {os.environ['HF_TOKEN']}"
    return h


def hf_json(url: str) -> dict:
    last: Exception | None = None
    for attempt in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=_headers()), timeout=60) as r:
                return json.loads(r.read())
        except Exception as e:  # noqa: BLE001 - retried, then raised
            last = e
            time.sleep(10 * (attempt + 1))
    raise SystemExit(f"Hugging-Face-API nicht erreichbar: {last}")


def resolve(revision: str | None) -> dict:
    url = f"{HF_API}/revision/{revision}?blobs=true" if revision else f"{HF_API}?blobs=true"
    info = hf_json(url)
    sha = info["sha"]
    for s in info.get("siblings", []):
        if s.get("rfilename", "").rsplit("/", 1)[-1] == FILE:
            return {
                "hf_repo": HF_REPO,
                "hf_sha": sha,
                "hf_last_modified": info.get("lastModified"),
                "file": s["rfilename"],
                "expected_bytes": s.get("size"),
                "expected_sha256": (s.get("lfs") or {}).get("sha256"),
            }
    raise SystemExit(f"{FILE} nicht im Datensatz {HF_REPO}@{sha}")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(src: dict, dest: Path) -> dict:
    url = f"https://huggingface.co/datasets/{HF_REPO}/resolve/{src['hf_sha']}/{src['file']}"
    cmd = ["curl", "-fL", "-C", "-", "--retry", "8", "--retry-all-errors", "--retry-delay", "15", "-sS", "-A", UA, "-o", str(dest), url]
    if os.environ.get("HF_TOKEN"):
        cmd[1:1] = ["-H", f"Authorization: Bearer {os.environ['HF_TOKEN']}"]
    dest.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    for attempt in range(3):
        r = subprocess.run(cmd)
        if r.returncode == 0:
            break
        print(f"curl Fehler {r.returncode} (Versuch {attempt + 1}); setze fort", file=sys.stderr)
        time.sleep(20)
    else:
        raise SystemExit("Download fehlgeschlagen")
    seconds = round(time.monotonic() - t0, 1)
    size = dest.stat().st_size
    if src.get("expected_bytes") not in (None, size):
        raise SystemExit(f"Größe {size} statt {src['expected_bytes']} Bytes – abgebrochen")
    t1 = time.monotonic()
    digest = sha256_file(dest)
    if src.get("expected_sha256") and digest != src["expected_sha256"]:
        raise SystemExit(f"sha256 {digest} statt {src['expected_sha256']} – abgebrochen")
    return {"url": url, "bytes": size, "sha256": digest, "seconds": seconds, "sha256_seconds": round(time.monotonic() - t1, 1)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True, help="Zieldatei food.parquet")
    ap.add_argument("--meta", required=True, help="source.json")
    ap.add_argument("--revision", help="Commit des HF-Datensatzes (Nachbau); Standard: aktueller Stand")
    a = ap.parse_args(argv)
    src = resolve(a.revision)
    print(json.dumps(src, indent=2), flush=True)
    res = download(src, Path(a.out))
    meta = {
        **{k: src[k] for k in ("hf_repo", "hf_sha", "hf_last_modified", "file")},
        **res,
        "downloaded_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    Path(a.meta).write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(meta, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
