"""Prints a folder as base64 tar.gz between markers into the job log (lines of 4,096 characters).

Artefact downloads are not possible from the development sandbox (B1 report, open item 3), so the
basis build prints its inspection folder (report, samples, a copy of the pack) into the log, where
`gh api repos/<repo>/actions/jobs/<id>/logs` can fetch it. Markers as `probes/print_archive.sh`
(`===PROBE-ARCHIVE-BEGIN <bytes>===` … `===PROBE-ARCHIVE-END===`), so the same extractor works.
"""
from __future__ import annotations

import base64
import io
import sys
import tarfile
from pathlib import Path

LINE = 4096


def archive_bytes(folder: Path) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=9) as tar:
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                info = tar.gettarinfo(str(p), arcname=str(p.relative_to(folder)))
                info.mtime = 0
                info.uid = info.gid = 0
                info.uname = info.gname = ""
                with p.open("rb") as f:
                    tar.addfile(info, f)
    return buf.getvalue()


def print_folder(folder: Path, limit: int = 8 * 1024 * 1024, out=None) -> int:
    out = out or sys.stdout
    data = archive_bytes(folder)
    if len(data) > limit:
        print(f"Archiv {len(data)} Bytes – zu groß fürs Log ({limit}).", file=out)
        return len(data)
    text = base64.b64encode(data).decode("ascii")
    print(f"===PROBE-ARCHIVE-BEGIN {len(data)}===", file=out)
    for i in range(0, len(text), LINE):
        print(text[i: i + LINE], file=out)
    print("===PROBE-ARCHIVE-END===", file=out, flush=True)
    return len(data)


if __name__ == "__main__":
    print_folder(Path(sys.argv[1]))
