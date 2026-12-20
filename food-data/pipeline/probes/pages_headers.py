#!/usr/bin/env python3
"""Probe W6: how does the real GitHub Pages serve the catalogue (PLAN-WEB 8 W6)?

For `manifest.json`, every pack the live manifest lists, a missing pack file, `index.html` and
`sw.js`: response headers of HEAD and GET, each without and with `Accept-Encoding: gzip, br`; the
decoded bytes of every pack must match the manifest (`bytes`, `sha256`); a missing file must come
back as the SPA 404 page (HTTP 404, text/html), which the app rejects.

    python -I food-data/pipeline/probes/pages_headers.py --base https://weijulian.github.io/trainhard-web --out probe-out/w6
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

KEEP = (
    "content-type",
    "content-encoding",
    "content-length",
    "cache-control",
    "access-control-allow-origin",
    "cross-origin-resource-policy",
    "etag",
    "last-modified",
    "expires",
    "vary",
    "age",
    "x-cache",
    "x-proxy-cache",
    "accept-ranges",
    "server",
)


def curl(url: str, head: bool, enc: str | None, body_path: Path | None) -> dict:
    cmd = ["curl", "-sS", "-o", str(body_path) if body_path else "/dev/null", "-D", "-", "-w", "\n__STATUS__%{http_code} __SIZE__%{size_download}"]
    if head:
        cmd.insert(1, "-I")
        cmd[cmd.index("-o") : cmd.index("-o") + 2] = []
    if enc:
        cmd += ["-H", f"Accept-Encoding: {enc}"]
    cmd.append(f"{url}{'&' if '?' in url else '?'}w6={int(time.time() * 1000)}")
    r = subprocess.run(cmd, capture_output=True, text=True)
    raw = r.stdout
    status = raw.rsplit("__STATUS__", 1)[-1].split()[0] if "__STATUS__" in raw else None
    size = raw.rsplit("__SIZE__", 1)[-1].strip() if "__SIZE__" in raw else None
    headers: dict[str, str] = {}
    for line in raw.split("__STATUS__")[0].splitlines():
        if ":" in line and not line.startswith("HTTP/"):
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return {"method": "HEAD" if head else "GET", "accept_encoding": enc, "status": int(status) if status and status.isdigit() else None,
            "downloaded_bytes": int(size) if size and size.isdigit() else None, "headers": {k: headers[k] for k in KEEP if k in headers}, "stderr": r.stderr.strip()[:200]}


def sha_of_decoded(path: Path, encoding: str | None) -> tuple[int, str]:
    data = path.read_bytes()
    if encoding == "gzip":
        import gzip

        data = gzip.decompress(data)
    elif encoding == "br":
        try:
            import brotli  # type: ignore

            data = brotli.decompress(data)
        except ImportError:
            return -1, "brotli-Modul fehlt"
    return len(data), hashlib.sha256(data).hexdigest()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--strict", action="store_true", help="Exit-Code 1, wenn das Ergebnis nicht PASS ist (Live-Prüfung im Daten-Workflow)")
    ap.add_argument("--expect-release-tag", help="das Live-Manifest muss diesen release_tag tragen")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    base = a.base.rstrip("/")
    tmp = out / "bodies"
    tmp.mkdir(exist_ok=True)
    results: list[dict] = []
    mres = curl(f"{base}/food-data/manifest.json", False, None, tmp / "manifest.json")
    manifest = None
    try:
        manifest = json.loads((tmp / "manifest.json").read_text(encoding="utf-8"))
    except (ValueError, OSError):
        pass
    targets = [("manifest", f"{base}/food-data/manifest.json", None), ("missing-pack", f"{base}/food-data/does-not-exist-0.0.0.sqlite", None),
               ("index", f"{base}/index.html", None), ("sw", f"{base}/sw.js", None)]
    for p in (manifest or {}).get("packs", []):
        targets.append((f"pack-{p['id']}", f"{base}/food-data/{p['file']}", p))
    for label, url, pack in targets:
        for enc in (None, "gzip, br"):
            for head in (True, False):
                body = tmp / f"{label}-{'enc' if enc else 'plain'}.bin" if not head else None
                r = curl(url, head, enc, body)
                r.update({"label": label, "url": url})
                if body is not None and body.exists() and pack is not None:
                    ce = r["headers"].get("content-encoding")
                    n, sha = sha_of_decoded(body, ce.split(",")[0].strip() if ce else None)
                    r["decoded_bytes"] = n
                    r["decoded_sha256"] = sha
                    r["matches_manifest"] = n == pack["bytes"] and sha == pack["sha256"]
                results.append(r)
                print(f"{label:16} {r['method']:4} enc={enc or '-':9} -> {r['status']} {r['headers'].get('content-type')} ce={r['headers'].get('content-encoding')} "
                      f"len={r['headers'].get('content-length')} {'match' if r.get('matches_manifest') else ''}", flush=True)
    for f in tmp.glob("*.bin"):
        f.unlink()
    packs_ok = [r for r in results if r["label"].startswith("pack-") and r["method"] == "GET"]
    missing = [r for r in results if r["label"] == "missing-pack" and r["method"] == "GET"]
    verdict = {
        "manifest_200_json": mres["status"] == 200 and manifest is not None and manifest.get("manifest_version") == 1,
        "manifest_content_type": mres["headers"].get("content-type"),
        "packs_listed": len((manifest or {}).get("packs", [])),
        "packs_match_after_decoding": bool(packs_ok) and all(r.get("matches_manifest") for r in packs_ok),
        "pack_encodings": sorted({str(r["headers"].get("content-encoding")) for r in packs_ok}),
        "missing_is_404_html": bool(missing) and all(r["status"] == 404 and "text/html" in (r["headers"].get("content-type") or "") for r in missing),
        "cache_control": sorted({str(r["headers"].get("cache-control")) for r in results if r["method"] == "GET"}),
        "acao": sorted({str(r["headers"].get("access-control-allow-origin")) for r in results if r["method"] == "GET"}),
    }
    if a.expect_release_tag:
        verdict["release_tag_ok"] = (manifest or {}).get("release_tag") == a.expect_release_tag
    verdict["pass"] = bool(verdict["manifest_200_json"] and verdict["packs_match_after_decoding"] and verdict["missing_is_404_html"]
                           and verdict.get("release_tag_ok", True))
    (out / "w6-pages-headers.json").write_text(json.dumps({"verdict": verdict, "manifest": manifest, "requests": results}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    md = ["# W6 – Auslieferung durch GitHub Pages", "", f"Basis `{base}`", "", f"- **Ergebnis:** {'PASS' if verdict['pass'] else 'FAIL'}"]
    md += [f"- {k}: `{v}`" for k, v in verdict.items() if k != "pass"]
    md += ["", "| Ziel | Methode | Accept-Encoding | Status | content-type | content-encoding | content-length | cache-control | ACAO | dekodiert = Manifest |", "|---|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        h = r["headers"]
        md.append(f"| {r['label']} | {r['method']} | {r['accept_encoding'] or '-'} | {r['status']} | {h.get('content-type', '')} | {h.get('content-encoding', '')} | {h.get('content-length', '')} | {h.get('cache-control', '')} | {h.get('access-control-allow-origin', '')} | {r.get('matches_manifest', '')} |")
    (out / "w6-pages-headers.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps(verdict, indent=2, ensure_ascii=False))
    return 1 if a.strict and not verdict["pass"] else 0


if __name__ == "__main__":
    sys.exit(main())
