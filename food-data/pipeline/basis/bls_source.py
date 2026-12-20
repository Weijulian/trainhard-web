"""BLS 4.0 input: download from the official source and verify the pinned SHA-256 (PLAN 5.7 step 1,
PLAN-WEB 6.3, probe P3).

The Bundeslebensmittelschlüssel 4.0 (Max Rubner-Institut, CC BY 4.0) is offered on
https://blsdb.de/download behind a per-visit token link (`assets/uploads/BLS_4_0_2025_DE.zip?token=…`).
The DOI landing page (openagrar.de) runs a proof-of-work bot check, blsdb.de does not (P3). This
module fetches the download page, follows the token link and accepts the zip only if its SHA-256
equals the value pinned in `food-data/basis/bls/SOURCE.md`. Any other file (a new BLS release, a
changed zip, an error page) stops the build: the previous basis release stays valid.

No mirrors: development mirrors had inconsistent micronutrient units (PLAN 5.7 step 1).
"""
from __future__ import annotations

import hashlib
import html
import http.cookiejar
import io
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

DOWNLOAD_PAGES = ("https://blsdb.de/download", "https://www.blsdb.de/download")
ZIP_NAME = "BLS_4_0_2025_DE.zip"
DATA_MEMBER = "BLS_4_0_2025_DE/BLS_4_0_Daten_2025_DE.xlsx"
COMPONENTS_MEMBER = "BLS_4_0_2025_DE/BLS_4_0_Components_DE_EN.xlsx"
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) TrainHard-food-data (https://github.com/Weijulian/trainhard-web/issues)"
MAX_BYTES = 200 * 1024 * 1024
ATTR_RE = re.compile(r"""(?:href|src)\s*=\s*["']([^"']+)["']""", re.I)
SHA_RE = re.compile(r"sha256[^0-9a-f]*`?([0-9a-f]{64})`?", re.I)


class SourceError(RuntimeError):
    """The official BLS file could not be fetched or is not the pinned file."""


@dataclass(frozen=True)
class BlsFiles:
    zip_path: Path
    zip_sha256: str
    data_xlsx: bytes
    components_xlsx: bytes
    download_url: str
    page_licence_text: str


def pinned_sha256(source_md: Path) -> str:
    """The SHA-256 pinned in SOURCE.md (first `sha256 … <64 hex>` on a line starting with `- `)."""
    for line in source_md.read_text(encoding="utf-8").splitlines():
        if line.lstrip().startswith("- ") and "sha256" in line.lower():
            m = SHA_RE.search(line)
            if m:
                return m.group(1).lower()
    raise SourceError(f"{source_md}: keine gepinnte sha256")


_OPENER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def _get(url: str, max_bytes: int, timeout: int = 120) -> tuple[bytes, str]:
    """GET with one cookie jar for the whole download (the site keeps a session between page and file)."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*", "Accept-Language": "de,en;q=0.8"})
    with _OPENER.open(req, timeout=timeout) as r:  # noqa: S310 (fixed https hosts)
        body = r.read(max_bytes + 1)
        if len(body) > max_bytes:
            raise SourceError(f"{url}: mehr als {max_bytes} Bytes")
        return body, r.geturl()


def licence_snippet(page: bytes) -> str:
    """Visible text around the CC BY mention of the download page (for REPORT.md, PLAN 5.7 step 1)."""
    text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", page.decode("utf-8", "replace"), flags=re.S | re.I)
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    text = re.sub(r"\s+", " ", text)
    m = re.search(r"(?i)(cc[ -]?by|creative commons|namensnennung)", text)
    if not m:
        return ""
    start = max(0, m.start() - 240)
    lead = text.rfind("Die Daten", start, m.start())   # the licence sentence of blsdb.de starts here
    if lead >= 0:
        start = lead
    return text[start: m.end() + 240].strip()


def page_summary(page: bytes) -> str:
    """Short description of a page without the expected link (title, size, zip/upload links)."""
    text = page.decode("utf-8", "replace")
    title = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
    hrefs = [html.unescape(h) for h in ATTR_RE.findall(text)]
    hrefs = [h for h in hrefs if re.search(r"zip|download", h, re.I)]
    return f"{len(page)} Bytes, Titel {title.group(1).strip()[:60] if title else None!r}, Links {hrefs[:12]}"


def download_page_links(page: bytes, base: str) -> list[str]:
    """Links to the site's own download page carrying the session token (`/download?token=…`)."""
    out: list[str] = []
    for h in re.findall(r"""href\s*=\s*["']([^"']+)["']""", page.decode("utf-8", "replace"), re.I):
        u = urllib.parse.urljoin(base, html.unescape(h))
        p = urllib.parse.urlparse(u)
        if p.scheme == "https" and p.netloc == urllib.parse.urlparse(base).netloc and p.path.rstrip("/").endswith("/download") and "token=" in p.query and u not in out:
            out.append(u)
    return out


def token_links(page: bytes, base: str) -> list[str]:
    """Links to the zip. The site writes attribute values with HTML entities (`assets&#47;uploads…`),
    so every href/src value is unescaped before it is compared (as probe P3 did)."""
    out: list[str] = []
    for raw in ATTR_RE.findall(page.decode("utf-8", "replace")):
        u = urllib.parse.urljoin(base, html.unescape(raw))
        if u.startswith("https://") and urllib.parse.urlparse(u).path.endswith("/" + ZIP_NAME) and u not in out:
            out.append(u)
    return out


def open_zip(data: bytes) -> tuple[bytes, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set(z.namelist())
        for member in (DATA_MEMBER, COMPONENTS_MEMBER):
            if member not in names:
                raise SourceError(f"{ZIP_NAME}: {member} fehlt (Inhalt: {sorted(names)})")
        return z.read(DATA_MEMBER), z.read(COMPONENTS_MEMBER)


def load_local(zip_path: Path, expected_sha256: str) -> BlsFiles:
    data = zip_path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if sha != expected_sha256:
        raise SourceError(f"{zip_path}: sha256 {sha} ≠ gepinnt {expected_sha256}")
    data_xlsx, comp_xlsx = open_zip(data)
    return BlsFiles(zip_path, sha, data_xlsx, comp_xlsx, f"file:{zip_path.name}", "")


def fetch(work: Path, expected_sha256: str, attempts: int = 3) -> BlsFiles:
    """Downloads the zip from the official download page (token link) into `work` and verifies it."""
    work.mkdir(parents=True, exist_ok=True)
    target = work / ZIP_NAME
    if target.exists():
        try:
            return load_local(target, expected_sha256)
        except SourceError:
            target.unlink()
    errors: list[str] = []
    for attempt in range(1, attempts + 1):
        for page_url in DOWNLOAD_PAGES:
            try:
                home = page_url.rsplit("/", 1)[0] + "/"
                _get(home, 5 * 1024 * 1024)
                page, final = _get(page_url, 5 * 1024 * 1024)
                links = token_links(page, final)
                seen = {final}
                # the site guards its pages with a per-session token (`/download?token=…`): the zip link
                # appears on the tokenised download page of the same session
                for _ in range(2):
                    if links:
                        break
                    nxt = [u for u in download_page_links(page, final) if u not in seen]
                    if not nxt:
                        break
                    seen.add(nxt[0])
                    page, final = _get(nxt[0], 5 * 1024 * 1024)
                    links = token_links(page, final)
                if not links:
                    errors.append(f"{page_url}: kein Link auf {ZIP_NAME} ({page_summary(page)})")
                    continue
                body, got_url = _get(links[0], MAX_BYTES, timeout=300)
                sha = hashlib.sha256(body).hexdigest()
                if sha != expected_sha256:
                    raise SourceError(
                        f"{got_url.split('?')[0]}: sha256 {sha} ({len(body)} Bytes) ≠ gepinnt {expected_sha256}. "
                        "Neue BLS-Datei? Erst prüfen (Spalten, Einheiten, Lizenz), dann SOURCE.md und die Version anheben."
                    )
                target.write_bytes(body)
                data_xlsx, comp_xlsx = open_zip(body)
                return BlsFiles(target, sha, data_xlsx, comp_xlsx, got_url.split("?")[0], licence_snippet(page))
            except SourceError:
                raise
            except (urllib.error.URLError, TimeoutError, OSError, zipfile.BadZipFile) as e:
                errors.append(f"Versuch {attempt} {page_url}: {type(e).__name__}: {e}")
        time.sleep(10 * attempt)
    raise SourceError("BLS-Download fehlgeschlagen: " + " | ".join(errors[-6:]))
