"""Snapshot publisher (W7, PLAN-WEB 6.1, 6.2, gate 12) against throwaway local git repos.

Every test builds a bare "origin" whose `main` is one commit with web-app files, publishes the tiny
TEST pack with `publish.snapshot` and checks: one commit, app files byte-identical, no `.github/`,
leased push conflicts, the retry, and an app publish after a data snapshot that needs no reset.
No network; git runs only inside pytest's tmp_path.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

FOOD_DATA = Path(__file__).resolve().parents[1]
REPO_ROOT = FOOD_DATA.parent
sys.path.insert(0, str(FOOD_DATA / "pipeline"))

import manifest as manifest_mod  # noqa: E402
import publish  # noqa: E402
import testpack  # noqa: E402

APP_FILES = {
    "index.html": b"<!doctype html><title>TrainHard</title>\n",
    "404.html": b"<!doctype html><title>404</title>\n",
    "sw.js": b"// service worker build A\n",
    ".nojekyll": b"",
    "manifest.webmanifest": b'{"name":"TrainHard"}\n',
    "_expo/static/js/web/entry-a.js": b"console.log('a')\n",
    "README.md": b"# trainhard-web\n",
}
REPO = "https://github.com/Weijulian/trainhard-web"


@pytest.fixture(autouse=True)
def _git_env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home / ".gitconfig"))
    for k in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(k, "test")
    for k in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(k, "test@example.invalid")


def run(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


def write_tree(root: Path, files: dict[str, bytes]) -> None:
    for name, data in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)


def make_origin(tmp: Path, files: dict[str, bytes] | None = None) -> Path:
    origin = tmp / "origin.git"
    run(tmp, "init", "--quiet", "--bare", "-b", "main", str(origin))
    work = tmp / "seed"
    run(tmp, "init", "--quiet", "-b", "main", str(work))
    write_tree(work, APP_FILES if files is None else files)
    run(work, "add", "-A")
    run(work, "commit", "--quiet", "-m", "TrainHard Web A")
    run(work, "push", "--quiet", str(origin), "main")
    return origin


def clone_site(tmp: Path, origin: Path, name: str = "site") -> Path:
    site = tmp / name
    run(tmp, "clone", "--quiet", "--depth=1", "--branch", "main", f"file://{origin}", str(site))
    return site


def build_dist(tmp: Path, site: Path, date: str = "2026-12-20", tag: str | None = None, name: str = "dist") -> tuple[Path, str]:
    dist = tmp / name
    if dist.exists():
        shutil.rmtree(dist)
    tag = tag or f"daten-{date}-test1"
    url = f"{REPO}/releases/tag/{tag}"
    testpack.build(dist, date, f"{date}T19:00:00Z", url, REPO, "0" * 40)
    run(site, "fetch", "--quiet", "--depth=1", "origin", "+refs/heads/main:refs/remotes/origin/main")
    run(site, "checkout", "--quiet", "--force", "--detach", "refs/remotes/origin/main")
    prev_path = site / "food-data" / "manifest.json"
    prev = json.loads(prev_path.read_text()) if prev_path.is_file() else None
    m = manifest_mod.build_manifest(dist, prev, site / "food-data", tag, url, "0" * 40, f"{date}T19:00:00Z")
    manifest_mod.write_outputs(dist, m)
    assert manifest_mod.check_dir(dist).ok, manifest_mod.check_dir(dist).problems
    return dist, tag


def plan_for(site: Path, dist: Path | None, message: str = "Lebensmitteldaten TEST") -> publish.SnapshotPlan:
    return publish.SnapshotPlan(site=site, dist=dist, licence_dir=FOOD_DATA, readme=REPO_ROOT / "README.md", message=message)


def remote_files(origin: Path, rev: str = "main") -> dict[str, bytes]:
    names = run(origin, "ls-tree", "-r", "--name-only", rev).splitlines()
    return {n: subprocess.run(["git", "-C", str(origin), "show", f"{rev}:{n}"], check=True, capture_output=True).stdout for n in names}


def commit_count(origin: Path) -> int:
    return int(run(origin, "rev-list", "--count", "main"))


def app_publish(tmp: Path, origin: Path, build: str) -> str:
    """What scripts/publish-pages.sh (app repo) does: reset to origin/main, replace everything except
    .git .github food-data README.md LICENSE CNAME, one orphan commit, leased push."""
    co = tmp / f"app-{build}"
    if not co.exists():
        run(tmp, "clone", "--quiet", f"file://{origin}", str(co))
    run(co, "fetch", "--quiet", "origin")
    lease = run(co, "rev-parse", "origin/main")
    run(co, "reset", "--quiet", "--hard", "origin/main")
    for p in co.iterdir():
        if p.name in (".git", ".github", "food-data", "README.md", "LICENSE", "CNAME"):
            continue
        shutil.rmtree(p) if p.is_dir() else p.unlink()
    write_tree(co, {
        "index.html": f"<!doctype html><title>TrainHard {build}</title>\n".encode(),
        "404.html": b"<!doctype html><title>404</title>\n",
        "sw.js": f"// service worker build {build}\n".encode(),
        ".nojekyll": b"",
        "manifest.webmanifest": b'{"name":"TrainHard"}\n',
        f"_expo/static/js/web/entry-{build}.js": b"console.log('b')\n",
    })
    run(co, "checkout", "--quiet", "--orphan", f"snap-{build}")
    run(co, "add", "-A")
    run(co, "commit", "--quiet", "-m", f"TrainHard Web {build}")
    run(co, "push", "--quiet", f"--force-with-lease=main:{lease}", "origin", f"HEAD:main")
    return run(co, "rev-parse", "HEAD")


# --------------------------------------------------------------------------------------------


def test_data_snapshot_publishes_one_commit_and_keeps_app_files(tmp_path):
    origin = make_origin(tmp_path)
    site = clone_site(tmp_path, origin)
    dist, tag = build_dist(tmp_path, site)
    res = publish.snapshot(plan_for(site, dist), do_push=True, log=lambda *_: None)
    assert res["pushed"] is True
    assert commit_count(origin) == 1
    assert run(origin, "rev-parse", "main") == res["commit"]
    files = remote_files(origin)
    for name, data in APP_FILES.items():
        if name != "README.md":
            assert files[name] == data, name
    assert not any(n.startswith(".github/") for n in files)
    assert not any(n.startswith(("food-data/pipeline/", "food-data/schema/", "food-data/shared/", "food-data/tests/")) for n in files)
    m = json.loads(files["food-data/manifest.json"])
    assert m["release_tag"] == tag
    assert [p["file"] for p in m["packs"]] == ["basis-0.0.1-test.20261220.sqlite"]
    assert m["packs"][0]["kind"] == "fixture" and m["packs"][0]["pack_release_tag"] == tag
    for name in publish.LICENCE_FILES:
        assert files[f"food-data/{name}"] == (FOOD_DATA / name).read_bytes(), name
    assert files["README.md"] == (REPO_ROOT / "README.md").read_bytes()
    out = tmp_path / "check"
    run(tmp_path, "clone", "--quiet", f"file://{origin}", str(out))
    assert manifest_mod.check_dir(out / "food-data").ok
    g = res["attempts"][-1]["gate12"]
    assert g["ok"] and "index.html" not in g["changed"] and "food-data/manifest.json" in g["changed"]


def test_dry_run_pushes_nothing(tmp_path):
    origin = make_origin(tmp_path)
    before = run(origin, "rev-parse", "main")
    site = clone_site(tmp_path, origin)
    dist, _ = build_dist(tmp_path, site)
    res = publish.snapshot(plan_for(site, dist), do_push=False, log=lambda *_: None)
    assert res["pushed"] is False and res["attempts"][0]["gate12"]["ok"]
    assert run(origin, "rev-parse", "main") == before


def test_unchanged_snapshot_without_dist_is_allowed(tmp_path):
    """The W7 token probe: an unchanged snapshot (no dist, no licence files) is a valid publish."""
    origin = make_origin(tmp_path)
    site = clone_site(tmp_path, origin)
    plan = publish.SnapshotPlan(site=site, dist=None, licence_dir=None, readme=None, message="W7")
    res = publish.snapshot(plan, do_push=True, log=lambda *_: None)
    assert res["pushed"] and commit_count(origin) == 1
    assert res["attempts"][0]["gate12"]["changed"] == []


def test_racing_app_publish_makes_the_lease_fail_and_the_retry_succeeds(tmp_path, monkeypatch):
    origin = make_origin(tmp_path)
    site = clone_site(tmp_path, origin)
    dist, _ = build_dist(tmp_path, site)
    real_push = publish.push
    calls = {"n": 0}

    def racing_push(plan, commit, lease):
        calls["n"] += 1
        if calls["n"] == 1:
            app_publish(tmp_path, origin, "B")  # the app deploy wins the race
        return real_push(plan, commit, lease)

    monkeypatch.setattr(publish, "push", racing_push)
    res = publish.snapshot(plan_for(site, dist), do_push=True, retries=1, log=lambda *_: None)
    assert calls["n"] == 2
    assert "push_error" in res["attempts"][0] and res["attempts"][0]["lease"] != res["attempts"][1]["lease"]
    assert res["pushed"] and commit_count(origin) == 1
    files = remote_files(origin)
    assert files["sw.js"] == b"// service worker build B\n"  # the app publish is kept
    assert "_expo/static/js/web/entry-B.js" in files and "_expo/static/js/web/entry-a.js" not in files
    assert "food-data/manifest.json" in files


def test_racing_publish_without_retry_fails_cleanly(tmp_path, monkeypatch):
    origin = make_origin(tmp_path)
    site = clone_site(tmp_path, origin)
    dist, _ = build_dist(tmp_path, site)
    real_push = publish.push

    def racing_push(plan, commit, lease):
        app_publish(tmp_path, origin, "C")
        return real_push(plan, commit, lease)

    monkeypatch.setattr(publish, "push", racing_push)
    with pytest.raises(publish.LeaseError):
        publish.snapshot(plan_for(site, dist), do_push=True, retries=0, log=lambda *_: None)
    files = remote_files(origin)
    assert files["sw.js"] == b"// service worker build C\n"
    assert "food-data/manifest.json" not in files and commit_count(origin) == 1


def test_app_publish_after_data_snapshot_needs_no_reset_and_keeps_food_data(tmp_path):
    origin = make_origin(tmp_path)
    site = clone_site(tmp_path, origin)
    dist, _ = build_dist(tmp_path, site)
    publish.snapshot(plan_for(site, dist), do_push=True, log=lambda *_: None)
    data_files = {n: d for n, d in remote_files(origin).items() if n.startswith("food-data/") or n == "README.md"}
    app_publish(tmp_path, origin, "D")
    files = remote_files(origin)
    assert commit_count(origin) == 1
    assert files["sw.js"] == b"// service worker build D\n"
    for n, d in data_files.items():
        assert files[n] == d, n
    # and the next data snapshot builds on the app's state without any manual step
    dist2, tag2 = build_dist(tmp_path, site, date="2026-12-21", name="dist2")
    res = publish.snapshot(plan_for(site, dist2), do_push=True, log=lambda *_: None)
    files = remote_files(origin)
    assert res["pushed"] and commit_count(origin) == 1
    assert files["sw.js"] == b"// service worker build D\n"
    assert json.loads(files["food-data/manifest.json"])["release_tag"] == tag2


def test_previous_pack_kept_and_fixture_dropped_for_a_real_pack(tmp_path):
    origin = make_origin(tmp_path)
    site = clone_site(tmp_path, origin)
    dist1, _ = build_dist(tmp_path, site, date="2026-12-20", name="d1")
    publish.snapshot(plan_for(site, dist1), do_push=True, log=lambda *_: None)
    dist2, _ = build_dist(tmp_path, site, date="2026-12-21", name="d2")
    publish.snapshot(plan_for(site, dist2), do_push=True, log=lambda *_: None)
    files = remote_files(origin)
    assert "food-data/basis-0.0.1-test.20261220.sqlite" in files  # previous test pack (test after test)
    assert "food-data/basis-0.0.1-test.20261221.sqlite" in files
    assert [p["file"] for p in json.loads(files["food-data/manifest.json"])["packs"]] == ["basis-0.0.1-test.20261221.sqlite"]
    # a real basis pack replaces the fixtures: neither test file stays on main
    dist3 = tmp_path / "d3"
    tag3 = "daten-2026-12-28"
    testpack.build(dist3, "2026-12-28", "2026-12-28T13:00:00Z", f"{REPO}/releases/tag/{tag3}", REPO, "1" * 40)
    real = next(dist3.glob("*.sqlite"))
    import sqlite3

    con = sqlite3.connect(real)
    con.execute("UPDATE meta SET value = 'release' WHERE key = 'pack_kind'")
    con.execute("UPDATE meta SET value = '1.0.0' WHERE key = 'data_version'")
    con.commit()
    con.close()
    real.rename(dist3 / "basis-1.0.0.sqlite")
    prev = json.loads(files["food-data/manifest.json"])
    m = manifest_mod.build_manifest(dist3, prev, None, tag3, f"{REPO}/releases/tag/{tag3}", "1" * 40, "2026-12-28T13:00:00Z")
    manifest_mod.write_outputs(dist3, m)
    publish.snapshot(plan_for(site, dist3), do_push=True, log=lambda *_: None)
    files = remote_files(origin)
    packs = sorted(n for n in files if n.endswith(".sqlite"))
    assert packs == ["food-data/basis-1.0.0.sqlite"]


def test_publisher_never_overwrites_a_published_pack_with_other_bytes(tmp_path):
    """Defence in depth behind manifest.immutability_problems: even with a manifest built without the
    previous one, a pack file the live manifest lists is never replaced in place."""
    origin = make_origin(tmp_path)
    site = clone_site(tmp_path, origin)
    dist1, _ = build_dist(tmp_path, site, date="2026-12-20", name="d1")
    publish.snapshot(plan_for(site, dist1), do_push=True, log=lambda *_: None)
    before = run(origin, "rev-parse", "main")
    dist2 = tmp_path / "d2"
    tag2 = "daten-2026-12-20-test2"
    testpack.build(dist2, "2026-12-20", "2026-12-20T21:00:00Z", f"{REPO}/releases/tag/{tag2}", REPO, "0" * 40)  # same name, new bytes
    m2 = manifest_mod.build_manifest(dist2, None, None, tag2, f"{REPO}/releases/tag/{tag2}", "0" * 40, "2026-12-20T21:00:00Z")
    manifest_mod.write_outputs(dist2, m2)
    with pytest.raises(publish.PublishError, match="schon veröffentlicht"):
        publish.snapshot(plan_for(site, dist2), do_push=True, log=lambda *_: None)
    assert run(origin, "rev-parse", "main") == before
    # with the previous manifest the build itself refuses it already
    prev = json.loads(remote_files(origin)["food-data/manifest.json"])
    with pytest.raises(ValueError, match="gleiche Datei/Version"):
        manifest_mod.build_manifest(dist2, prev, None, tag2, f"{REPO}/releases/tag/{tag2}", "0" * 40, "2026-12-20T21:00:00Z")


def _commit_tree(tmp: Path, origin: Path, files: dict[str, bytes]) -> tuple[Path, str, str]:
    site = clone_site(tmp, origin, "g12")
    lease = run(site, "rev-parse", "HEAD")
    write_tree(site, files)
    run(site, "add", "-A")
    tree = run(site, "write-tree")
    commit = run(site, "commit-tree", tree, "-m", "x")
    return site, lease, commit


@pytest.mark.parametrize(
    "change, needle",
    [
        ({"index.html": b"changed"}, "index.html ist nicht byte-gleich"),
        ({"sw.js": b"changed"}, "sw.js ist nicht byte-gleich"),
        ({".github/workflows/food-data.yml": b"on: push\n"}, ".github/workflows/food-data.yml"),
        ({"food-data/pipeline/publish.py": b"print()\n"}, "food-data/pipeline/publish.py"),
        ({"food-data/schema/off.sql": b"--\n"}, "food-data/schema/off.sql"),
        ({"_expo/static/js/web/entry-a.js": b"changed"}, "Änderung außerhalb des Datenteils: _expo"),
        ({"food-data/evil.py": b"print()\n"}, "food-data/evil.py"),
    ],
)
def test_gate12_rejects(tmp_path, change, needle):
    origin = make_origin(tmp_path)
    site, lease, commit = _commit_tree(tmp_path, origin, change)
    g = publish.gate12(site, lease, commit)
    assert not g.ok
    assert any(needle in p for p in g.problems), g.problems


def test_gate12_rejects_removed_nojekyll_and_size(tmp_path):
    origin = make_origin(tmp_path)
    site = clone_site(tmp_path, origin, "g12")
    lease = run(site, "rev-parse", "HEAD")
    (site / ".nojekyll").unlink()
    write_tree(site, {"food-data/big-1.sqlite": b"x" * 2048})
    run(site, "add", "-A")
    commit = run(site, "commit-tree", run(site, "write-tree"), "-m", "x")
    g = publish.gate12(site, lease, commit, max_food_data_bytes=1024)
    assert not g.ok
    assert any(".nojekyll fehlt im Snapshot" in p for p in g.problems)
    assert any("food-data/ ist 2048 Bytes" in p for p in g.problems)


def test_gate12_refuses_a_main_without_web_app(tmp_path):
    origin = make_origin(tmp_path, {"README.md": b"# empty\n"})
    site, lease, commit = _commit_tree(tmp_path, origin, {"food-data/manifest.json": b"{}"})
    g = publish.gate12(site, lease, commit)
    assert not g.ok and any("keine Web-App auf main" in p for p in g.problems)


def test_publish_refuses_a_broken_manifest_before_committing(tmp_path):
    origin = make_origin(tmp_path)
    before = run(origin, "rev-parse", "main")
    site = clone_site(tmp_path, origin)
    dist, _ = build_dist(tmp_path, site)
    m = json.loads((dist / "manifest.json").read_text())
    m["packs"][0]["sha256"] = "0" * 64
    (dist / "manifest.json").write_text(json.dumps(m))
    with pytest.raises(publish.PublishError, match="Gate 13"):
        publish.snapshot(plan_for(site, dist), do_push=True, log=lambda *_: None)
    assert run(origin, "rev-parse", "main") == before


def test_licence_and_readme_files_exist_in_the_pipeline_branch():
    for name in publish.LICENCE_FILES:
        assert (FOOD_DATA / name).is_file(), name
    assert (REPO_ROOT / "README.md").read_text(encoding="utf-8").count("Produktdaten: © Open Food Facts-Mitwirkende · Lizenz: ODbL") >= 1
    odbl = (FOOD_DATA / "ODbL-1.0.txt").read_text(encoding="utf-8")
    assert "Open Database License" in odbl and "4.6" in odbl
    assert "Attribution 4.0 International" in (FOOD_DATA / "CC-BY-4.0.txt").read_text(encoding="utf-8")
    assert "Database Contents License" in (FOOD_DATA / "DbCL-1.0.txt").read_text(encoding="utf-8")
    assert os.access(FOOD_DATA / "pipeline" / "publish.py", os.R_OK)
