#!/usr/bin/env python3
"""Retention of the data releases `daten-YYYY-MM-DD[-suffix]` (PLAN 5.11, PLAN-WEB 6.3).

Kept:
  - every release a manifest still points to (`release_tag` and each pack's `pack_release_tag`,
    of the live manifest and of the previous one whose files are still on `main`);
  - the newest 8 real (weekly) releases;
  - the first real release of each month for 24 months;
  - the newest 2 TEST releases (suffix `test…`, published by `only: test` runs).
Never touched: drafts, and releases whose tag does not look like `daten-YYYY-MM-DD[-suffix]` (they
were not made by the data workflow). A deleted release also loses its tag.

Dry run by default (prints the plan as JSON); `--apply` deletes.

    python -I food-data/pipeline/prune_releases.py --repo owner/name --manifest food-data/manifest.json [--apply]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

TAG_RE = re.compile(r"^daten-(\d{4}-\d{2}-\d{2})(?:-([a-z0-9][a-z0-9.]*))?$")
KEEP_WEEKLY = 8
KEEP_MONTHS = 24
KEEP_TESTS = 2


@dataclass(frozen=True)
class Release:
    id: int
    tag: str
    day: dt.date
    suffix: str | None
    created_at: str
    draft: bool = False

    @property
    def is_test(self) -> bool:
        return bool(self.suffix) and self.suffix.startswith("test")


def parse_release(raw: dict) -> Release | None:
    """A data-workflow release, or None for anything else (never touched)."""
    tag = raw.get("tag_name") or ""
    m = TAG_RE.match(tag)
    if not m:
        return None
    try:
        day = dt.date.fromisoformat(m.group(1))
    except ValueError:
        return None
    return Release(id=int(raw["id"]), tag=tag, day=day, suffix=m.group(2), created_at=str(raw.get("created_at") or ""), draft=bool(raw.get("draft")))


def referenced_tags(manifests: list[dict]) -> set[str]:
    tags: set[str] = set()
    for m in manifests:
        if not isinstance(m, dict):
            continue
        if isinstance(m.get("release_tag"), str):
            tags.add(m["release_tag"])
        for p in m.get("packs", []) if isinstance(m.get("packs"), list) else []:
            if isinstance(p, dict) and isinstance(p.get("pack_release_tag"), str):
                tags.add(p["pack_release_tag"])
    return tags


def plan(releases: list[Release], referenced: set[str], today: dt.date,
         keep_weekly: int = KEEP_WEEKLY, keep_months: int = KEEP_MONTHS, keep_tests: int = KEEP_TESTS) -> dict:
    """Returns {"keep": {tag: [reasons]}, "delete": [tags]} (pure, for tests)."""
    keep: dict[str, list[str]] = {}

    def mark(r: Release, why: str) -> None:
        keep.setdefault(r.tag, []).append(why)

    candidates = [r for r in releases if not r.draft]
    for r in candidates:
        if r.tag in referenced:
            mark(r, "im Manifest")
    order = lambda r: (r.day, r.created_at, r.tag)  # noqa: E731
    real = sorted((r for r in candidates if not r.is_test), key=order, reverse=True)
    for r in real[:keep_weekly]:
        mark(r, f"neueste {keep_weekly}")
    first_of_month: dict[tuple[int, int], Release] = {}
    for r in sorted(real, key=order):
        first_of_month.setdefault((r.day.year, r.day.month), r)
    for (y, mth), r in first_of_month.items():
        if (today.year * 12 + today.month) - (y * 12 + mth) < keep_months:
            mark(r, "erstes des Monats")
    tests = sorted((r for r in candidates if r.is_test), key=order, reverse=True)
    for r in tests[:keep_tests]:
        mark(r, f"neueste {keep_tests} Tests")
    delete = [r.tag for r in sorted(candidates, key=order) if r.tag not in keep]
    return {"keep": keep, "delete": delete}


# --------------------------------------------------------------------------------------------
# GitHub API


def api(method: str, path: str, token: str, base: str = "https://api.github.com") -> tuple[int, object]:
    req = urllib.request.Request(
        f"{base}{path}",
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "trainhard-food-data-prune",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw.decode("utf-8", "replace")


def list_releases(repo: str, token: str) -> list[dict]:
    out: list[dict] = []
    for page in range(1, 50):
        status, body = api("GET", f"/repos/{repo}/releases?per_page=100&page={page}", token)
        if status != 200 or not isinstance(body, list):
            raise RuntimeError(f"releases: HTTP {status} {body}")
        out += body
        if len(body) < 100:
            break
    return out


def delete_release(repo: str, token: str, r: Release) -> list[str]:
    log = []
    status, body = api("DELETE", f"/repos/{repo}/releases/{r.id}", token)
    log.append(f"Release {r.tag}: HTTP {status}")
    if status not in (204, 404):
        raise RuntimeError(f"Release {r.tag} löschen: HTTP {status} {body}")
    status, body = api("DELETE", f"/repos/{repo}/git/refs/tags/{urllib.parse.quote(r.tag)}", token)
    log.append(f"Tag {r.tag}: HTTP {status}")
    if status not in (204, 404, 422):
        raise RuntimeError(f"Tag {r.tag} löschen: HTTP {status} {body}")
    return log


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--manifest", action="append", default=[], help="manifest.json, deren Releases bleiben (mehrfach möglich)")
    ap.add_argument("--today", help="YYYY-MM-DD (Standard: heute, UTC)")
    ap.add_argument("--apply", action="store_true", help="wirklich löschen (sonst nur anzeigen)")
    ap.add_argument("--result")
    a = ap.parse_args(argv)
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        print("FEHLER: GITHUB_TOKEN fehlt", file=sys.stderr)
        return 1
    manifests = []
    for m in a.manifest:
        try:
            manifests.append(json.loads(Path(m).read_text(encoding="utf-8")))
        except (OSError, ValueError) as e:
            print(f"Warnung: {m} nicht lesbar ({e})", file=sys.stderr)
    if not manifests:
        print("FEHLER: kein lesbares Manifest – ohne Manifest wird nichts gelöscht", file=sys.stderr)
        return 1
    today = dt.date.fromisoformat(a.today) if a.today else dt.datetime.now(dt.timezone.utc).date()
    releases = [r for r in (parse_release(x) for x in list_releases(a.repo, token)) if r is not None]
    p = plan(releases, referenced_tags(manifests), today)
    p["applied"] = []
    if a.apply:
        by_tag = {r.tag: r for r in releases}
        for tag in p["delete"]:
            p["applied"] += delete_release(a.repo, token, by_tag[tag])
    text = json.dumps(p, indent=2, ensure_ascii=False)
    print(text)
    if a.result:
        Path(a.result).write_text(text + "\n", encoding="utf-8")
    print(f"{len(p['keep'])} Release(s) bleiben, {len(p['delete'])} {'gelöscht' if a.apply else 'würden gelöscht'}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
