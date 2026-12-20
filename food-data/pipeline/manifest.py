#!/usr/bin/env python3
"""Catalogue manifest (`food-data/manifest.json`) and gate 13 (PLAN 5.11, PLAN-WEB 4.1, 6.4).

Format (manifest_version 1; the app validates it with `parseManifest`, src/features/food/catalog/manifest.ts):

    { "manifest_version": 1, "built_at": "2026-12-21T13:52:10Z",
      "release_tag": "daten-2026-12-21",
      "release_url": "https://github.com/Weijulian/trainhard-web/releases/tag/daten-2026-12-21",
      "pipeline_commit": "<sha>",
      "packs": [ { "id": "off_at", "schema": "1.0", "version": "2026-12-21",
                   "file": "off_at-2026-12-21.sqlite", "bytes": 0, "sha256": "…", "rows": 0,
                   "licence": "ODbL-1.0", "kind": "release" } ] }

`file` is relative to the manifest (`food-data/`); there are no absolute URLs. `kind` is the pack's
`meta.pack_kind` ('release' | 'fixture'); the app ignores it, the publisher uses it so a fixture
(test) pack is never kept as the "previous version" of a real one.

Subcommands:
  build   write dist/manifest.json, dist/SHA256SUMS (and a minimal dist/REPORT.md if the build
          wrote none) from the packs in dist/ plus the packs carried over from the live manifest
  check   gate 13 on a directory (manifest valid, files exist, sha256/bytes/meta match)
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import shutil
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCHEMA_DIR = HERE.parent / "schema"

PACK_IDS = ("basis", "off_at")
EXPECTED_LICENCE = {"basis": "CC-BY-4.0", "off_at": "ODbL-1.0"}
FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.sqlite$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
SCHEMA_RE = re.compile(r"^\d+\.\d+$")
ISO_Z = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
#: An older schema major stays in the manifest this long after a new major appeared (PLAN 5.11).
OLD_MAJOR_DAYS = 56


def load_contract() -> dict:
    """food-data/schema/contract.json (copy of the app's src/db/catalog/ddl.ts constants)."""
    return json.loads((SCHEMA_DIR / "contract.json").read_text(encoding="utf-8"))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_meta(path: Path) -> dict[str, str]:
    """Reads the pack's `meta` table without changing the file (read-only, immutable)."""
    con = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
    try:
        return {k: v for k, v in con.execute("SELECT key, value FROM meta")}
    finally:
        con.close()


def pack_journal_mode(path: Path) -> str:
    con = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
    try:
        return str(con.execute("PRAGMA journal_mode").fetchone()[0]).lower()
    finally:
        con.close()


def schema_major(schema: str) -> int:
    return int(str(schema).split(".")[0])


def manifest_files(manifest: dict | None) -> set[str]:
    if not isinstance(manifest, dict):
        return set()
    return {p["file"] for p in manifest.get("packs", []) if isinstance(p, dict) and isinstance(p.get("file"), str)}


def is_fixture(entry: dict) -> bool:
    return entry.get("kind") == "fixture" or "-test" in str(entry.get("version", ""))


def files_to_keep(new_manifest: dict, old_manifest: dict | None) -> set[str]:
    """Pack files that stay in `food-data/` on main: every file of the new manifest plus the files of
    the previous manifest (= the previous version of each pack, for downloads that started before
    the switch). A previous fixture (test) pack is dropped as soon as the new manifest has a real
    pack of the same id."""
    keep = set(manifest_files(new_manifest))
    real_ids = {p["id"] for p in new_manifest.get("packs", []) if not is_fixture(p)}
    for p in (old_manifest or {}).get("packs", []) if isinstance(old_manifest, dict) else []:
        if not isinstance(p, dict) or not isinstance(p.get("file"), str) or not FILE_RE.match(p["file"]):
            continue
        if is_fixture(p) and p.get("id") in real_ids:
            continue
        keep.add(p["file"])
    return keep


def pack_entry(path: Path) -> dict:
    meta = read_meta(path)
    missing = [k for k in ("pack_id", "schema_version", "data_version", "rows", "licence", "pack_kind") if k not in meta]
    if missing:
        raise ValueError(f"{path.name}: meta ohne {', '.join(missing)}")
    return {
        "id": meta["pack_id"],
        "schema": meta["schema_version"],
        "version": meta["data_version"],
        "file": path.name,
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
        "rows": int(meta["rows"]),
        "licence": meta["licence"],
        "kind": meta["pack_kind"],
    }


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_manifest(
    dist: Path,
    previous: dict | None,
    carry_dir: Path | None,
    release_tag: str,
    release_url: str,
    pipeline_commit: str,
    built_at: str | None = None,
) -> dict:
    """New manifest from the packs in `dist/` (built this run) plus the current packs of the previous
    manifest for ids that were not rebuilt (copied from `carry_dir` into `dist/`, so every release is
    self-contained). A previous pack of an older schema major stays listed for 8 weeks."""
    built_at = built_at or utc_now()
    new_entries = [pack_entry(p) for p in sorted(dist.glob("*.sqlite"))]
    by_id: dict[str, dict] = {}
    for e in new_entries:
        if e["id"] not in PACK_IDS:
            raise ValueError(f"{e['file']}: unbekannte pack_id {e['id']!r}")
        if e["id"] in by_id:
            raise ValueError(f"zwei neue Pakete für {e['id']}: {by_id[e['id']]['file']}, {e['file']}")
        by_id[e["id"]] = e
    any_real = any(not is_fixture(e) for e in new_entries)
    packs = list(new_entries)
    now = dt.datetime.strptime(built_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    for old in (previous or {}).get("packs", []) if isinstance(previous, dict) else []:
        if not isinstance(old, dict) or old.get("id") not in PACK_IDS:
            continue
        if any_real and is_fixture(old):
            continue  # a release never carries a test pack along
        new = by_id.get(old["id"])
        entry = dict(old)
        if new is not None:
            if old.get("file") == new["file"] or schema_major(old["schema"]) == schema_major(new["schema"]):
                continue  # replaced by the new version of the same major
            entry.setdefault("superseded_at", built_at)
        if "superseded_at" in entry:
            since = dt.datetime.strptime(entry["superseded_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
            if (now - since).days >= OLD_MAJOR_DAYS:
                continue  # the old major was offered for 8 weeks
        if carry_dir is None:
            raise ValueError(f"{old['file']} soll übernommen werden, aber --carry-dir fehlt")
        src = carry_dir / old["file"]
        if not src.is_file():
            raise ValueError(f"{old['file']} steht im bisherigen Manifest, fehlt aber in {carry_dir}")
        if src.stat().st_size != old["bytes"] or sha256_file(src) != old["sha256"]:
            raise ValueError(f"{old['file']} in {carry_dir} passt nicht zum bisherigen Manifest (sha256/bytes)")
        if not (dist / old["file"]).exists():
            shutil.copyfile(src, dist / old["file"])
        packs.append(entry)
    packs.sort(key=lambda p: (PACK_IDS.index(p["id"]), -schema_major(p["schema"]), p["file"]))
    return {
        "manifest_version": 1,
        "built_at": built_at,
        "release_tag": release_tag,
        "release_url": release_url,
        "pipeline_commit": pipeline_commit,
        "packs": packs,
    }


def default_report(manifest: dict) -> str:
    lines = [
        f"# Lebensmitteldaten {manifest['release_tag']}",
        "",
        f"Erstellt: {manifest['built_at']} · Pipeline-Commit `{manifest.get('pipeline_commit', '')}`",
        "",
        "| Paket | Version | Datei | Größe | Zeilen | Lizenz | Art |",
        "|---|---|---|---:|---:|---|---|",
    ]
    for p in manifest["packs"]:
        lines.append(f"| {p['id']} | {p['version']} | `{p['file']}` | {p['bytes']} | {p['rows']} | {p['licence']} | {p.get('kind', '')} |")
    return "\n".join(lines) + "\n"


def write_outputs(dist: Path, manifest: dict) -> None:
    if not (dist / "REPORT.md").is_file():
        (dist / "REPORT.md").write_text(default_report(manifest), encoding="utf-8")
    (dist / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    names = sorted({p["file"] for p in manifest["packs"]}) + ["REPORT.md", "manifest.json"]
    (dist / "SHA256SUMS").write_text("".join(f"{sha256_file(dist / n)}  {n}\n" for n in names), encoding="utf-8")


# --------------------------------------------------------------------------------------------
# gate 13


@dataclass
class Gate13Result:
    ok: bool
    problems: list[str] = field(default_factory=list)
    packs: int = 0


def check_manifest_object(m: object) -> list[str]:
    """Structure rules (a superset of the app's parseManifest)."""
    p: list[str] = []
    if not isinstance(m, dict):
        return ["manifest.json ist kein Objekt"]
    if m.get("manifest_version") != 1:
        p.append("manifest_version != 1")
    if not isinstance(m.get("built_at"), str) or not ISO_Z.match(m["built_at"]):
        p.append("built_at fehlt oder ist kein UTC-Zeitstempel (YYYY-MM-DDTHH:MM:SSZ)")
    tag = m.get("release_tag")
    if not isinstance(tag, str) or not re.match(r"^daten-\d{4}-\d{2}-\d{2}(-[a-z0-9]+)?$", tag):
        p.append("release_tag fehlt oder hat nicht die Form daten-YYYY-MM-DD")
    url = m.get("release_url")
    if not isinstance(url, str) or not url.startswith("https://") or (isinstance(tag, str) and not url.endswith(f"/releases/tag/{tag}")):
        p.append("release_url fehlt, ist nicht https oder zeigt nicht auf release_tag")
    packs = m.get("packs")
    if not isinstance(packs, list) or not packs:
        p.append("packs fehlt oder ist leer")
        return p
    files: set[str] = set()
    ids_major: set[tuple[str, int]] = set()
    for i, e in enumerate(packs):
        where = f"packs[{i}]"
        if not isinstance(e, dict):
            p.append(f"{where} ist kein Objekt")
            continue
        if e.get("id") not in PACK_IDS:
            p.append(f"{where}.id unbekannt: {e.get('id')!r}")
        if not isinstance(e.get("schema"), str) or not SCHEMA_RE.match(e["schema"]):
            p.append(f"{where}.schema ungültig")
        if not isinstance(e.get("version"), str) or not e["version"].strip():
            p.append(f"{where}.version fehlt")
        f = e.get("file")
        if not isinstance(f, str) or not FILE_RE.match(f) or "/" in f or ".." in f:
            p.append(f"{where}.file ist kein relativer Paketname: {f!r}")
        elif f in files:
            p.append(f"{where}.file doppelt: {f}")
        else:
            files.add(f)
        if not isinstance(e.get("bytes"), int) or isinstance(e.get("bytes"), bool) or e["bytes"] <= 0:
            p.append(f"{where}.bytes ungültig")
        if not isinstance(e.get("sha256"), str) or not SHA_RE.match(e["sha256"]):
            p.append(f"{where}.sha256 ungültig")
        if not isinstance(e.get("rows"), int) or isinstance(e.get("rows"), bool) or e["rows"] < 0:
            p.append(f"{where}.rows ungültig")
        if e.get("id") in EXPECTED_LICENCE and e.get("licence") != EXPECTED_LICENCE[e["id"]]:
            p.append(f"{where}.licence muss {EXPECTED_LICENCE[e['id']]} sein, nicht {e.get('licence')!r}")
        if e.get("id") in PACK_IDS and isinstance(e.get("schema"), str) and SCHEMA_RE.match(e["schema"]):
            key = (e["id"], schema_major(e["schema"]))
            if key in ids_major:
                p.append(f"{where}: zweites Paket {e['id']} mit Schema-Major {key[1]}")
            ids_major.add(key)
    return p


def check_dir(directory: Path) -> Gate13Result:
    """Gate 13 on a `food-data/` directory: manifest valid, every listed file exists with the listed
    bytes and sha256, and its `meta` agrees with the entry (id, schema, version, rows, licence,
    required keys, search rule, journal_mode delete)."""
    mpath = directory / "manifest.json"
    if not mpath.is_file():
        return Gate13Result(False, [f"{mpath} fehlt"])
    try:
        m = json.loads(mpath.read_text(encoding="utf-8"))
    except ValueError as e:
        return Gate13Result(False, [f"manifest.json ist kein JSON: {e}"])
    problems = check_manifest_object(m)
    if problems:
        return Gate13Result(False, problems)
    contract = load_contract()
    for e in m["packs"]:
        f = directory / e["file"]
        if not f.is_file():
            problems.append(f"{e['file']} fehlt")
            continue
        if f.stat().st_size != e["bytes"]:
            problems.append(f"{e['file']}: {f.stat().st_size} Bytes statt {e['bytes']}")
        if sha256_file(f) != e["sha256"]:
            problems.append(f"{e['file']}: sha256 passt nicht")
        try:
            meta = read_meta(f)
            jm = pack_journal_mode(f)
        except sqlite3.Error as err:
            problems.append(f"{e['file']}: keine lesbare SQLite-Datei ({err})")
            continue
        missing = [k for k in contract["required_meta_keys"] if k not in meta]
        if missing:
            problems.append(f"{e['file']}: meta ohne {', '.join(missing)}")
        for key, mkey in (("id", "pack_id"), ("schema", "schema_version"), ("version", "data_version"), ("licence", "licence")):
            if str(meta.get(mkey)) != str(e[key]):
                problems.append(f"{e['file']}: meta.{mkey}={meta.get(mkey)!r}, Manifest {key}={e[key]!r}")
        if str(meta.get("rows")) != str(e["rows"]):
            problems.append(f"{e['file']}: meta.rows={meta.get('rows')!r}, Manifest rows={e['rows']}")
        if meta.get("search_rule") != contract["search_rule"]:
            problems.append(f"{e['file']}: meta.search_rule={meta.get('search_rule')!r}")
        if schema_major(e["schema"]) != contract["schema_major"] and "superseded_at" not in e:
            problems.append(f"{e['file']}: Schema-Major {e['schema']} != {contract['schema_major']}")
        if jm != "delete":
            problems.append(f"{e['file']}: journal_mode {jm} statt delete")
        if e.get("kind") is not None and meta.get("pack_kind") != e["kind"]:
            problems.append(f"{e['file']}: meta.pack_kind={meta.get('pack_kind')!r}, Manifest kind={e['kind']!r}")
    return Gate13Result(not problems, problems, len(m["packs"]))


# --------------------------------------------------------------------------------------------
# CLI


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--dist", required=True)
    b.add_argument("--previous", help="bisheriges manifest.json (z. B. vom main-Checkout)")
    b.add_argument("--carry-dir", help="Ordner mit den bisherigen Paketen (food-data/ von main)")
    b.add_argument("--release-tag", required=True)
    b.add_argument("--release-url", required=True)
    b.add_argument("--pipeline-commit", required=True)
    b.add_argument("--built-at")
    c = sub.add_parser("check")
    c.add_argument("dir")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        dist = Path(a.dist)
        prev = None
        if a.previous and Path(a.previous).is_file():
            try:
                prev = json.loads(Path(a.previous).read_text(encoding="utf-8"))
            except ValueError:
                print(f"Warnung: {a.previous} ist kein JSON – nichts wird übernommen", file=sys.stderr)
        try:
            m = build_manifest(dist, prev, Path(a.carry_dir) if a.carry_dir else None, a.release_tag, a.release_url, a.pipeline_commit, a.built_at)
        except (ValueError, sqlite3.Error) as e:
            print(f"FEHLER: {e}", file=sys.stderr)
            return 1
        write_outputs(dist, m)
        g = check_dir(dist)
        if not g.ok:
            print("Gate 13 (Manifest) fehlgeschlagen:\n  " + "\n  ".join(g.problems), file=sys.stderr)
            return 1
        print(json.dumps(m, indent=2, ensure_ascii=False))
        print(f"Gate 13 ok: {g.packs} Paket(e).")
        return 0
    g = check_dir(Path(a.dir))
    if g.ok:
        print(f"Gate 13 ok: {g.packs} Paket(e).")
        return 0
    print("Gate 13 (Manifest) fehlgeschlagen:\n  " + "\n  ".join(g.problems), file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
