#!/usr/bin/env python3
"""Probe P3: can the GitHub runner download the official BLS 4.0 file (PLAN 5.7, PLAN-WEB 6.3, 8 P3)?

The Bundeslebensmittelschlüssel 4.0 (Max Rubner-Institut, CC BY 4.0 since Dec 2025, DOI
10.25826/Data20251217-134202-0) is published on blsdb.de, which is known to run a bot check. The
probe does not guess a mirror; it follows only official sources:

  1. DataCite metadata of the DOI (api.datacite.org) -> landing URL and any content URLs;
  2. the DOI resolver (doi.org, redirects recorded) and the landing page;
  3. the BLS home pages (blsdb.de, www.blsdb.de) and their download pages;
  4. every link on those pages that points to an .xlsx/.zip file whose name mentions BLS;

then downloads each candidate (at most 5, each <= 300 MB), records HTTP status, content type, size
and SHA-256, unpacks zips, and checks the header row of each workbook (the BLS component codes the
basis build needs: ENERCC, PROT625, FAT, CHO, FIBT, SUGAR, FASAT, NACL, OLSAC, plus a code and a name
column) and the number of data rows (about 7,140 foods).

    python -I food-data/pipeline/probes/bls.py --out probe-out/p3 [--keep-files]

Output: bls-probe.md, bls-probe.json and (with --keep-files) the downloaded files under files/.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import io
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

DOI = "10.25826/Data20251217-134202-0"
UA_BROWSERLIKE = "Mozilla/5.0 (X11; Linux x86_64) TrainHard-food-data-probe (https://github.com/Weijulian/trainhard-web/issues)"
START_PAGES = [
    f"https://doi.org/{DOI}",
    "https://blsdb.de/",
    "https://www.blsdb.de/",
    "https://blsdb.de/download",
    "https://www.blsdb.de/download",
    "https://www.mri.bund.de/de/institute/ernaehrungsverhalten/forschungsprojekte/bls/",
]
EXPECTED_CODES = ["ENERCC", "PROT625", "FAT", "CHO", "FIBT", "SUGAR", "FASAT", "NACL", "OLSAC"]
MAX_BYTES = 300 * 1024 * 1024
MAX_CANDIDATES = 5
LINK_RE = re.compile(r"""(?:href|src)\s*=\s*["']([^"']+)["']""", re.I)


def fetch(url: str, max_bytes: int = 5 * 1024 * 1024, timeout: int = 60) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA_BROWSERLIKE, "Accept": "*/*", "Accept-Language": "de,en;q=0.8"})
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(max_bytes + 1)
            return {
                "url": url,
                "final_url": r.geturl(),
                "status": r.status,
                "content_type": r.headers.get("content-type"),
                "content_length": r.headers.get("content-length"),
                "server": r.headers.get("server"),
                "truncated": len(body) > max_bytes,
                "bytes": min(len(body), max_bytes),
                "ms": int((time.monotonic() - t0) * 1000),
                "_body": body[:max_bytes],
            }
    except urllib.error.HTTPError as e:
        body = e.read(200_000)
        return {"url": url, "final_url": e.geturl(), "status": e.code, "content_type": e.headers.get("content-type"), "server": e.headers.get("server"),
                "bytes": len(body), "ms": int((time.monotonic() - t0) * 1000), "_body": body, "error": f"HTTP {e.code}"}
    except Exception as e:  # noqa: BLE001
        return {"url": url, "error": f"{type(e).__name__}: {e}", "ms": int((time.monotonic() - t0) * 1000)}


def page_hints(body: bytes) -> dict:
    text = body.decode("utf-8", "replace")
    title = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
    low = text.lower()
    return {
        "title": html.unescape(title.group(1).strip())[:160] if title else None,
        "bot_check_hint": any(k in low for k in ("captcha", "challenge", "cf-chl", "are you a robot", "bot-check", "botcheck", "friendly-captcha", "altcha", "anubis")),
        "mentions_cc_by": "cc by 4.0" in low or "creativecommons.org/licenses/by/4.0" in low,
    }


def links(base: str, body: bytes) -> list[str]:
    text = body.decode("utf-8", "replace")
    out = []
    for m in LINK_RE.finditer(text):
        u = urllib.parse.urljoin(base, html.unescape(m.group(1)))
        if u.startswith("http") and u not in out:
            out.append(u)
    return out


def is_candidate(u: str) -> bool:
    path = urllib.parse.urlparse(u).path.lower()
    return path.endswith((".xlsx", ".zip", ".xls", ".csv")) and "bls" in path


def check_workbook(name: str, data: bytes) -> dict:
    try:
        import openpyxl
    except ImportError:
        return {"name": name, "error": "openpyxl fehlt"}
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:  # noqa: BLE001
        return {"name": name, "error": f"kein lesbares xlsx: {type(e).__name__}: {e}"}
    sheets = []
    for ws in wb.worksheets:
        header_rows = []
        n = 0
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i < 4:
                header_rows.append([str(c) if c is not None else "" for c in row][:400])
            n += 1
        flat = " | ".join(" | ".join(r) for r in header_rows)
        found = {c: bool(re.search(rf"(^|[^A-Z0-9]){c}([^A-Z0-9]|$)", flat)) for c in EXPECTED_CODES}
        sheets.append({
            "sheet": ws.title,
            "rows": n,
            "columns": max((len(r) for r in header_rows), default=0),
            "header_codes_found": found,
            "all_codes_found": all(found.values()),
            "first_header_cells": header_rows[0][:25] if header_rows else [],
            "second_row_cells": header_rows[1][:25] if len(header_rows) > 1 else [],
        })
    wb.close()
    return {"name": name, "sheets": sheets, "header_ok": any(s["all_codes_found"] for s in sheets)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--keep-files", action="store_true")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    report: dict = {"doi": DOI, "pages": [], "candidates": [], "downloads": []}

    dc = fetch(f"https://api.datacite.org/dois/{urllib.parse.quote(DOI, safe='')}")
    dc_body = dc.pop("_body", b"")
    report["datacite"] = {k: v for k, v in dc.items()}
    extra_pages: list[str] = []
    try:
        attrs = json.loads(dc_body)["data"]["attributes"]
        report["datacite"].update(
            {
                "landing_url": attrs.get("url"),
                "content_url": attrs.get("contentUrl"),
                "titles": [t.get("title") for t in attrs.get("titles", [])],
                "publisher": attrs.get("publisher"),
                "publication_year": attrs.get("publicationYear"),
                "rights": attrs.get("rightsList"),
                "version": attrs.get("version"),
                "formats": attrs.get("formats"),
                "sizes": attrs.get("sizes"),
                "related": [r.get("relatedIdentifier") for r in attrs.get("relatedIdentifiers", [])][:20],
            }
        )
        if attrs.get("url"):
            extra_pages.append(attrs["url"])
        for cu in attrs.get("contentUrl") or []:
            report["candidates"].append(cu)
    except (ValueError, KeyError, TypeError) as e:
        report["datacite"]["parse_error"] = repr(e)

    seen_pages = set()
    for url in extra_pages + START_PAGES:
        if url in seen_pages:
            continue
        seen_pages.add(url)
        r = fetch(url)
        body = r.pop("_body", b"")
        r.update(page_hints(body) if body else {})
        found = [u for u in links(r.get("final_url") or url, body) if is_candidate(u)] if body else []
        sub = [u for u in links(r.get("final_url") or url, body) if re.search(r"download|daten|bls", u, re.I) and not is_candidate(u)][:15] if body else []
        r["candidate_links"] = found
        r["related_links"] = sub
        report["pages"].append(r)
        for u in found:
            if u not in report["candidates"]:
                report["candidates"].append(u)
        print(f"{url} -> {r.get('status', r.get('error'))} {r.get('final_url')} title={r.get('title')!r} bot={r.get('bot_check_hint')} kandidaten={len(found)}", flush=True)
    # one more level: download/daten pages linked from the start pages
    for p in list(report["pages"]):
        for u in p.get("related_links", [])[:6]:
            if u in seen_pages or len(seen_pages) > 25:
                continue
            seen_pages.add(u)
            r = fetch(u)
            body = r.pop("_body", b"")
            r.update(page_hints(body) if body else {})
            found = [x for x in links(r.get("final_url") or u, body) if is_candidate(x)] if body else []
            r["candidate_links"] = found
            report["pages"].append(r)
            for x in found:
                if x not in report["candidates"]:
                    report["candidates"].append(x)
            print(f"  {u} -> {r.get('status', r.get('error'))} kandidaten={len(found)}", flush=True)

    files_dir = out / "files"
    for url in report["candidates"][:MAX_CANDIDATES]:
        r = fetch(url, max_bytes=MAX_BYTES, timeout=300)
        body = r.pop("_body", b"")
        d = {k: v for k, v in r.items()}
        if body and not r.get("error"):
            d["sha256"] = hashlib.sha256(body).hexdigest()
            d["magic"] = body[:4].hex()
            checks = []
            name = urllib.parse.unquote(urllib.parse.urlparse(r.get("final_url") or url).path.rsplit("/", 1)[-1]) or "download.bin"
            if body[:2] == b"PK" and name.lower().endswith(".zip"):
                with zipfile.ZipFile(io.BytesIO(body)) as z:
                    d["zip_members"] = [{"name": i.filename, "bytes": i.file_size} for i in z.infolist()]
                    for i in z.infolist():
                        if i.filename.lower().endswith(".xlsx"):
                            data = z.read(i)
                            c = check_workbook(i.filename, data)
                            c["sha256"] = hashlib.sha256(data).hexdigest()
                            checks.append(c)
            elif body[:2] == b"PK":
                checks.append(check_workbook(name, body))
            else:
                d["head"] = body[:200].decode("utf-8", "replace")
                d.update(page_hints(body))
            d["workbooks"] = checks
            if a.keep_files and (body[:2] == b"PK"):
                files_dir.mkdir(exist_ok=True)
                (files_dir / name).write_bytes(body)
                d["kept_as"] = f"files/{name}"
        report["downloads"].append(d)
        print(f"download {url} -> {d.get('status', d.get('error'))} {d.get('bytes')} B sha256={d.get('sha256')}", flush=True)

    ok_downloads = [d for d in report["downloads"] if d.get("sha256") and any(w.get("header_ok") for w in d.get("workbooks", []))]
    report["verdict"] = {
        "pass": bool(ok_downloads),
        "downloaded": [{"url": d["url"], "sha256": d["sha256"], "bytes": d["bytes"]} for d in ok_downloads],
        "bot_check_seen": any(p.get("bot_check_hint") for p in report["pages"]),
        "candidates": len(report["candidates"]),
    }
    (out / "bls-probe.json").write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")

    md = ["# P3 – BLS-4.0-Download auf dem Runner", "", f"DOI `{DOI}`", "",
          f"- **Ergebnis:** {'PASS' if report['verdict']['pass'] else 'FAIL'}",
          f"- Bot-Prüfung gesehen: {report['verdict']['bot_check_seen']}",
          f"- DataCite: Landing `{report['datacite'].get('landing_url')}`, Titel {report['datacite'].get('titles')}, Herausgeber {report['datacite'].get('publisher')}, Rechte {report['datacite'].get('rights')}",
          "", "## Seiten", "", "| URL | Status | Ziel | Titel | Bot-Hinweis | CC BY erwähnt | Kandidaten |", "|---|---|---|---|---|---|---|"]
    for p in report["pages"]:
        md.append(f"| {p['url']} | {p.get('status', p.get('error'))} | {p.get('final_url', '')} | {p.get('title', '')} | {p.get('bot_check_hint', '')} | {p.get('mentions_cc_by', '')} | {len(p.get('candidate_links', []))} |")
    md += ["", "## Downloads", ""]
    for d in report["downloads"]:
        md.append(f"- `{d['url']}` → {d.get('status', d.get('error'))}, {d.get('content_type')}, {d.get('bytes')} Bytes, sha256 `{d.get('sha256')}`")
        for w in d.get("workbooks", []):
            for s in w.get("sheets", []):
                md.append(f"  - {w['name']} / {s['sheet']}: {s['rows']} Zeilen, {s['columns']} Spalten, Codes {s['header_codes_found']}")
            if w.get("error"):
                md.append(f"  - {w['name']}: {w['error']}")
        if d.get("head"):
            md.append(f"  - Inhalt (Anfang): `{d['head'][:120]!r}`")
    (out / "bls-probe.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps(report["verdict"], indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
