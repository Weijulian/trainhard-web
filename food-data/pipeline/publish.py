#!/usr/bin/env python3
"""Snapshot publisher for `main` of Weijulian/trainhard-web (PLAN-WEB 6.1, 6.2, gate 12).

`main` is the GitHub Pages source and always exactly ONE commit (no history, no `.github/`).
Two publishers replace it: the app deploy (`scripts/publish-pages.sh` in the app repo) and this
data publisher. Each one replaces only its own part and pushes with a lease:

  1. start from the current `origin/main` tree (fetch, remember its SHA `L`);
  2. replace only the data part: `food-data/{manifest.json,SHA256SUMS,REPORT.md,*.sqlite}`, the
     licence files `food-data/{README.md,LICENSE,DATA-LICENSE.md,ODbL-1.0.txt,DbCL-1.0.txt,CC-BY-4.0.txt}` and
     the repository description `README.md` (all from the `pipeline` branch); app files stay;
  3. gate 13 (manifest) and gate 12 (app files byte-identical to `L`, no `.github/`, no pipeline
     sources, `food-data/` <= 150 MB), then one orphan commit with the whole tree;
  4. `git push --force-with-lease=main:L origin <commit>:refs/heads/main`; a concurrent publish
     makes the push fail and the publisher restarts at step 1 (one automatic retry);
  5. `verify-pages`: wait for the Pages build of that commit (request one if none started), then
     poll `food-data/manifest.json` until it shows the new release.

Subcommands:
  snapshot      steps 1-4 (`--push` to publish; without it a dry run that stops after the gates)
  gate12        check a snapshot commit/tree against `L` (used by tests and the dry run)
  verify-pages  step 5

Only the Python standard library is used. Run with `python -I` (no implicit imports from the
working directory); the sibling module `manifest.py` is imported explicitly from this folder.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import manifest as manifest_mod  # noqa: E402  (explicit path above, python -I friendly)

#: App files a data publish must never change (gate 12), compared blob by blob with `L`.
APP_SENTINELS = ("index.html", "sw.js", ".nojekyll")
#: Licence and description files of the data part, copied from the pipeline's `food-data/`.
LICENCE_FILES = ("README.md", "LICENSE", "DATA-LICENSE.md", "ODbL-1.0.txt", "DbCL-1.0.txt", "CC-BY-4.0.txt")
#: Generated files of the data part, copied from the build output (`dist/`).
DATA_FILES = ("manifest.json", "SHA256SUMS", "REPORT.md")
#: Paths a data snapshot may change compared with `L` (everything else must be byte-identical).
ALLOWED_CHANGE = re.compile(
    r"^(README\.md"
    r"|food-data/(manifest\.json|SHA256SUMS|REPORT\.md|README\.md|LICENSE|DATA-LICENSE\.md"
    r"|ODbL-1\.0\.txt|DbCL-1\.0\.txt|CC-BY-4\.0\.txt|[A-Za-z0-9][A-Za-z0-9._-]*\.sqlite))$"
)
#: Pipeline sources that must never reach `main` (they live on the `pipeline` branch).
FORBIDDEN_PREFIXES = (
    ".github/",
    "food-data/pipeline/",
    "food-data/schema/",
    "food-data/shared/",
    "food-data/basis/",
    "food-data/tests/",
    "food-data/data/",
)
FORBIDDEN_SUFFIXES = (".py", ".pyc")
MAX_FOOD_DATA_BYTES = 150 * 1024 * 1024
BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"


class PublishError(Exception):
    """A publish step or gate failed; nothing was pushed."""


class LeaseError(PublishError):
    """The leased push was refused: `origin/main` moved since step 1."""


# --------------------------------------------------------------------------------------------
# git helpers


def git(repo: Path, *args: str, check: bool = True, env: dict | None = None) -> str:
    full_env = dict(os.environ)
    full_env.setdefault("GIT_AUTHOR_NAME", BOT_NAME)
    full_env.setdefault("GIT_AUTHOR_EMAIL", BOT_EMAIL)
    full_env.setdefault("GIT_COMMITTER_NAME", full_env["GIT_AUTHOR_NAME"])
    full_env.setdefault("GIT_COMMITTER_EMAIL", full_env["GIT_AUTHOR_EMAIL"])
    if env:
        full_env.update(env)
    r = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        env=full_env,
    )
    if check and r.returncode != 0:
        raise PublishError(f"git {' '.join(args)} fehlgeschlagen ({r.returncode}): {r.stderr.strip() or r.stdout.strip()}")
    return r.stdout.strip() if check else (r.stdout + r.stderr).strip()


def tree_entries(repo: Path, rev: str) -> dict[str, tuple[str, str, int]]:
    """path -> (mode, blob sha, size) for every file of `rev` (recursive)."""
    out: dict[str, tuple[str, str, int]] = {}
    raw = subprocess.run(
        ["git", "-C", str(repo), "ls-tree", "-r", "-l", "-z", "--full-tree", rev],
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    for rec in raw.split("\0"):
        if not rec:
            continue
        meta, path = rec.split("\t", 1)
        mode, typ, sha, size = meta.split()
        if typ != "blob":
            # submodules (commit) are not expected on main; record them so gate 12 sees them
            out[path] = (mode, sha, -1)
            continue
        out[path] = (mode, sha, int(size))
    return out


# --------------------------------------------------------------------------------------------
# gate 12


@dataclass
class Gate12Result:
    ok: bool
    problems: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    food_data_bytes: int = 0
    files: int = 0

    def to_json(self) -> dict:
        return {
            "ok": self.ok,
            "problems": self.problems,
            "changed": self.changed,
            "food_data_bytes": self.food_data_bytes,
            "files": self.files,
        }


def gate12(repo: Path, lease: str, snapshot: str, max_food_data_bytes: int = MAX_FOOD_DATA_BYTES) -> Gate12Result:
    """Gate 12 (PLAN-WEB 6.4): a data snapshot never changes app files.

    - `index.html`, `sw.js`, `.nojekyll` exist in `L` and are byte-identical (same blob) in the snapshot;
    - every path that differs from `L` belongs to the data part (`ALLOWED_CHANGE`);
    - no `.github/` and no pipeline sources in the snapshot;
    - `food-data/` <= 150 MB.
    """
    old = tree_entries(repo, lease)
    new = tree_entries(repo, snapshot)
    problems: list[str] = []
    for f in APP_SENTINELS:
        if f not in old:
            problems.append(f"{f} fehlt im bisherigen Stand L – keine Web-App auf main, Datenveröffentlichung abgebrochen")
        elif f not in new:
            problems.append(f"{f} fehlt im Snapshot")
        elif old[f][:2] != new[f][:2]:
            problems.append(f"{f} ist nicht byte-gleich mit L")
    changed = sorted(p for p in set(old) | set(new) if old.get(p) != new.get(p))
    for p in changed:
        if not ALLOWED_CHANGE.match(p):
            problems.append(f"Änderung außerhalb des Datenteils: {p}")
    for p in new:
        if any(p.startswith(x) for x in FORBIDDEN_PREFIXES) or p.endswith(FORBIDDEN_SUFFIXES):
            problems.append(f"Pipeline-Datei oder Workflow im Snapshot: {p}")
        if new[p][2] < 0:
            problems.append(f"Kein normaler Dateieintrag (Submodul?): {p}")
    food_bytes = sum(v[2] for p, v in new.items() if p.startswith("food-data/") and v[2] > 0)
    if food_bytes > max_food_data_bytes:
        problems.append(f"food-data/ ist {food_bytes} Bytes groß (Grenze {max_food_data_bytes})")
    return Gate12Result(ok=not problems, problems=problems, changed=changed, food_data_bytes=food_bytes, files=len(new))


# --------------------------------------------------------------------------------------------
# snapshot


@dataclass
class SnapshotPlan:
    site: Path  # checkout of main (any state; it is reset)
    dist: Path | None  # build output with manifest.json, SHA256SUMS, REPORT.md and the new packs
    licence_dir: Path | None  # pipeline's food-data/ (licence + README files)
    readme: Path | None  # pipeline's root README.md (repo description)
    message: str
    remote: str = "origin"
    branch: str = "main"


def fetch_lease(plan: SnapshotPlan) -> str:
    """Step 1: fetch `origin/main` and reset the checkout to it; returns `L`."""
    git(plan.site, "fetch", "--quiet", "--depth=1", plan.remote, f"+refs/heads/{plan.branch}:refs/remotes/{plan.remote}/{plan.branch}")
    lease = git(plan.site, "rev-parse", "--verify", f"refs/remotes/{plan.remote}/{plan.branch}^{{commit}}")
    git(plan.site, "checkout", "--quiet", "--force", "--detach", lease)
    git(plan.site, "reset", "--quiet", "--hard", lease)
    git(plan.site, "clean", "-ffdxq")
    return lease


def _copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


def apply_data(plan: SnapshotPlan) -> dict:
    """Step 2: replace only the data part in the checkout. Returns a summary for the log."""
    summary: dict = {"packs_added": [], "packs_kept": [], "packs_removed": [], "files": []}
    fd = plan.site / "food-data"
    if plan.dist is not None:
        new_manifest_path = plan.dist / "manifest.json"
        if not new_manifest_path.is_file():
            raise PublishError(f"{new_manifest_path} fehlt")
        new_manifest = json.loads(new_manifest_path.read_text(encoding="utf-8"))
        old_manifest = None
        if (fd / "manifest.json").is_file():
            try:
                old_manifest = json.loads((fd / "manifest.json").read_text(encoding="utf-8"))
            except ValueError:
                old_manifest = None  # broken old manifest: nothing of it is kept as "previous"
        keep = manifest_mod.files_to_keep(new_manifest, old_manifest)
        # a published pack is immutable (manifest.immutability_problems): never overwrite a file the
        # live manifest lists with other bytes, whatever the build in dist/ says
        listed_now = manifest_mod.manifest_files(old_manifest)
        for name in sorted(keep & listed_now):
            src = plan.dist / name
            if src.is_file() and (fd / name).is_file() and manifest_mod.sha256_file(fd / name) != manifest_mod.sha256_file(src):
                raise PublishError(f"Paket {name} ist schon veröffentlicht und hätte jetzt andere Bytes – Version erhöhen oder Paket übernehmen")
        fd.mkdir(exist_ok=True)
        for p in sorted(fd.glob("*.sqlite")):
            if p.name not in keep:
                p.unlink()
                summary["packs_removed"].append(p.name)
        for name in sorted(keep):
            src = plan.dist / name
            if src.is_file():
                if not (fd / name).is_file() or manifest_mod.sha256_file(fd / name) != manifest_mod.sha256_file(src):
                    _copy(src, fd / name)
                    summary["packs_added"].append(name)
                else:
                    summary["packs_kept"].append(name)
            elif (fd / name).is_file():
                summary["packs_kept"].append(name)
            elif name in manifest_mod.manifest_files(new_manifest):
                raise PublishError(f"Paket {name} steht im neuen Manifest, liegt aber weder in dist/ noch auf main")
        for name in DATA_FILES:
            src = plan.dist / name
            if not src.is_file():
                raise PublishError(f"{src} fehlt")
            _copy(src, fd / name)
            summary["files"].append(f"food-data/{name}")
    if plan.licence_dir is not None:
        for name in LICENCE_FILES:
            src = plan.licence_dir / name
            if not src.is_file():
                raise PublishError(f"Lizenz-/Beschreibungsdatei fehlt: {src}")
            _copy(src, fd / name)
            summary["files"].append(f"food-data/{name}")
    if plan.readme is not None:
        if not plan.readme.is_file():
            raise PublishError(f"README fehlt: {plan.readme}")
        _copy(plan.readme, plan.site / "README.md")
        summary["files"].append("README.md")
    return summary


def make_commit(plan: SnapshotPlan) -> str:
    """Step 3: one orphan commit with the whole tree (no parent)."""
    git(plan.site, "add", "-A")
    tree = git(plan.site, "write-tree")
    return git(plan.site, "commit-tree", tree, "-m", plan.message)


def push(plan: SnapshotPlan, commit: str, lease: str) -> None:
    """Step 4: leased push. Raises LeaseError when origin/main moved."""
    r = subprocess.run(
        [
            "git",
            "-C",
            str(plan.site),
            "push",
            "--porcelain",
            f"--force-with-lease=refs/heads/{plan.branch}:{lease}",
            plan.remote,
            f"{commit}:refs/heads/{plan.branch}",
        ],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        text = (r.stdout + r.stderr).strip()
        if "stale info" in text or "rejected" in text or "fetch first" in text:
            raise LeaseError(f"Push mit Lease abgelehnt (origin/{plan.branch} hat sich bewegt): {text}")
        raise PublishError(f"Push fehlgeschlagen: {text}")


def snapshot(plan: SnapshotPlan, do_push: bool, retries: int = 1, log=print) -> dict:
    """Runs steps 1-4. Returns a JSON-able result. With `do_push=False` stops after the gates."""
    attempts: list[dict] = []
    for attempt in range(retries + 1):
        lease = fetch_lease(plan)
        summary = apply_data(plan)
        if plan.dist is not None:
            g13 = manifest_mod.check_dir(plan.site / "food-data")
            if not g13.ok:
                raise PublishError("Gate 13 (Manifest) fehlgeschlagen:\n  " + "\n  ".join(g13.problems))
        commit = make_commit(plan)
        g12 = gate12(plan.site, lease, commit)
        info = {"attempt": attempt + 1, "lease": lease, "commit": commit, "gate12": g12.to_json(), "apply": summary}
        attempts.append(info)
        if not g12.ok:
            raise PublishError("Gate 12 (Snapshot) fehlgeschlagen:\n  " + "\n  ".join(g12.problems))
        log(f"Snapshot {commit[:12]} auf Basis von L={lease[:12]}: {len(g12.changed)} geänderte Datei(en), food-data {g12.food_data_bytes} Bytes, Gate 12 ok.")
        if not do_push:
            return {"pushed": False, "commit": commit, "lease": lease, "attempts": attempts}
        try:
            push(plan, commit, lease)
        except LeaseError as e:
            info["push_error"] = str(e)
            if attempt < retries:
                log(f"{e}\nNeuer Versuch ab Schritt 1 …")
                continue
            raise
        git(plan.site, "reset", "--quiet", "--hard", commit)
        log(f"Veröffentlicht: {commit[:12]} → {plan.remote}/{plan.branch} (vorher {lease[:12]}).")
        return {"pushed": True, "commit": commit, "lease": lease, "attempts": attempts}
    raise PublishError("unreachable")  # pragma: no cover


# --------------------------------------------------------------------------------------------
# Pages verification (step 5)


def github_api(method: str, path: str, token: str, body: dict | None = None, api: str = "https://api.github.com") -> tuple[int, object]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        f"{api}{path}",
        data=data,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "trainhard-food-data-publisher",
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


def fetch_url(url: str, timeout: int = 30) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": "trainhard-food-data-publisher", "Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in e.headers.items()}, e.read()


def verify_pages(
    repo: str,
    commit: str,
    token: str,
    manifest_url: str | None = None,
    expect: dict | None = None,
    timeout: int = 600,
    request_build_after: int = 150,
    poll: int = 15,
    log=print,
) -> dict:
    """Waits until GitHub Pages built `commit`; requests a build if none started in time; then polls
    the live manifest until it matches `expect` (e.g. {"release_tag": ..., "built_at": ...})."""
    t0 = time.monotonic()
    result: dict = {"commit": commit, "build_requested": False, "build_seen": None, "build_status": None, "manifest_ok": None}
    requested = False
    while True:
        status, latest = github_api("GET", f"/repos/{repo}/pages/builds/latest", token)
        elapsed = int(time.monotonic() - t0)
        if status == 200 and isinstance(latest, dict):
            if latest.get("commit") == commit:
                result["build_seen"] = elapsed
                result["build_status"] = latest.get("status")
                if latest.get("status") == "built":
                    log(f"Pages-Build für {commit[:12]} fertig nach {elapsed} s (status built).")
                    break
                if latest.get("status") == "errored":
                    raise PublishError(f"Pages-Build für {commit[:12]} fehlgeschlagen: {latest.get('error')}")
            log(f"[{elapsed:>4} s] Pages latest: commit {str(latest.get('commit'))[:12]} status {latest.get('status')}")
        else:
            log(f"[{elapsed:>4} s] pages/builds/latest: HTTP {status} {latest}")
        if not requested and elapsed >= request_build_after and result["build_seen"] is None:
            s, body = github_api("POST", f"/repos/{repo}/pages/builds", token)
            requested = True
            result["build_requested"] = True
            result["build_request_status"] = s
            log(f"Kein Pages-Build für {commit[:12]} gestartet – Build angefordert: HTTP {s} {body}")
        if elapsed > timeout:
            raise PublishError(f"Pages hat {commit[:12]} nach {timeout} s nicht gebaut")
        time.sleep(poll)
    if manifest_url:
        while True:
            elapsed = int(time.monotonic() - t0)
            status, headers, body = fetch_url(f"{manifest_url}?t={int(time.time())}")
            got = None
            if status == 200:
                try:
                    got = json.loads(body)
                except ValueError:
                    got = None
            if isinstance(got, dict) and all(got.get(k) == v for k, v in (expect or {}).items()):
                result["manifest_ok"] = elapsed
                result["manifest_headers"] = {k: headers.get(k) for k in ("content-type", "cache-control", "access-control-allow-origin", "etag", "last-modified")}
                log(f"Live-Manifest zeigt den neuen Stand nach {elapsed} s.")
                break
            log(f"[{elapsed:>4} s] Live-Manifest noch alt: HTTP {status} {(got or {}).get('release_tag') if isinstance(got, dict) else body[:80]!r}")
            if elapsed > timeout + 300:
                raise PublishError(f"{manifest_url} zeigt nach {elapsed} s noch nicht den neuen Stand")
            time.sleep(poll)
    return result


def main_commit_count(repo: str, token: str, branch: str = "main") -> int:
    status, body = github_api("GET", f"/repos/{repo}/commits?sha={branch}&per_page=5", token)
    if status != 200 or not isinstance(body, list):
        raise PublishError(f"commits?sha={branch}: HTTP {status} {body}")
    return len(body)


# --------------------------------------------------------------------------------------------
# CLI


def _write_result(path: str | None, data: dict) -> None:
    if path:
        Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("snapshot", help="Schritte 1–4 (Snapshot von main)")
    s.add_argument("--site", required=True, help="Checkout von main (wird zurückgesetzt)")
    s.add_argument("--dist", help="Build-Ausgabe (manifest.json, SHA256SUMS, REPORT.md, neue Pakete); fehlt = Daten unverändert")
    s.add_argument("--licence-dir", help="food-data/ des pipeline-Zweigs (Lizenz- und README-Dateien)")
    s.add_argument("--readme", help="README.md des pipeline-Zweigs (Repo-Beschreibung)")
    s.add_argument("--message", required=True)
    s.add_argument("--push", action="store_true", help="wirklich veröffentlichen (sonst Probelauf bis nach den Gates)")
    s.add_argument("--retries", type=int, default=1)
    s.add_argument("--result", help="Ergebnis als JSON hierhin schreiben")

    g = sub.add_parser("gate12", help="Gate 12 für einen Snapshot-Commit prüfen")
    g.add_argument("--repo", required=True)
    g.add_argument("--lease", required=True)
    g.add_argument("--snapshot", required=True)

    v = sub.add_parser("verify-pages", help="Schritt 5: Pages-Build und Live-Manifest prüfen")
    v.add_argument("--repo", required=True, help="owner/name")
    v.add_argument("--commit", required=True)
    v.add_argument("--manifest-url")
    v.add_argument("--expect-release-tag")
    v.add_argument("--expect-built-at")
    v.add_argument("--timeout", type=int, default=600)
    v.add_argument("--request-build-after", type=int, default=150)
    v.add_argument("--expect-single-commit", action="store_true", help="main muss genau einen Commit haben")
    v.add_argument("--result")

    a = ap.parse_args(argv)
    try:
        if a.cmd == "snapshot":
            plan = SnapshotPlan(
                site=Path(a.site).resolve(),
                dist=Path(a.dist).resolve() if a.dist else None,
                licence_dir=Path(a.licence_dir).resolve() if a.licence_dir else None,
                readme=Path(a.readme).resolve() if a.readme else None,
                message=a.message,
            )
            res = snapshot(plan, do_push=a.push, retries=a.retries)
            _write_result(a.result, res)
            return 0
        if a.cmd == "gate12":
            res = gate12(Path(a.repo), a.lease, a.snapshot)
            print(json.dumps(res.to_json(), indent=2, ensure_ascii=False))
            return 0 if res.ok else 1
        if a.cmd == "verify-pages":
            token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
            if not token:
                raise PublishError("GITHUB_TOKEN fehlt")
            expect = {}
            if a.expect_release_tag:
                expect["release_tag"] = a.expect_release_tag
            if a.expect_built_at:
                expect["built_at"] = a.expect_built_at
            res = verify_pages(a.repo, a.commit, token, a.manifest_url, expect, a.timeout, a.request_build_after)
            if a.expect_single_commit:
                n = main_commit_count(a.repo, token)
                res["main_commits"] = n
                if n != 1:
                    raise PublishError(f"main hat {n} Commits statt genau einem")
                print("main hat genau einen Commit.")
            _write_result(a.result, res)
            return 0
    except PublishError as e:
        print(f"FEHLER: {e}", file=sys.stderr)
        return 1
    return 2  # pragma: no cover


if __name__ == "__main__":
    sys.exit(main())
