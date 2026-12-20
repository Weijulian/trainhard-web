"""Manifest, gate 13, release retention, test pack and the vendored app contracts (B1).

No network, no git. Runs on the runner as part of `pytest food-data/tests` (gate 10 of the
workflow) and locally.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import sqlite3
import sys
from pathlib import Path

import pytest

FOOD_DATA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FOOD_DATA / "pipeline"))

import manifest as m  # noqa: E402
import prune_releases as pr  # noqa: E402
import testpack  # noqa: E402

REPO = "https://github.com/Weijulian/trainhard-web"
CONTRACT = json.loads((FOOD_DATA / "schema" / "contract.json").read_text(encoding="utf-8"))


def url(tag: str) -> str:
    return f"{REPO}/releases/tag/{tag}"


def make_pack(d: Path, date: str = "2026-12-20", tag: str = "daten-2026-12-20-test1", kind: str = "fixture", version: str | None = None) -> Path:
    p = testpack.build(d, date, f"{date}T19:00:00Z", url(tag), REPO, "0" * 40)
    if kind != "fixture" or version:
        con = sqlite3.connect(p)
        con.execute("UPDATE meta SET value = ? WHERE key = 'pack_kind'", (kind,))
        if version:
            con.execute("UPDATE meta SET value = ? WHERE key = 'data_version'", (version,))
        con.commit()
        con.close()
        if version:
            p = p.rename(p.with_name(f"basis-{version}.sqlite"))
    return p


def built(tmp: Path, tag: str = "daten-2026-12-20-test1", previous: dict | None = None, carry: Path | None = None, **kw) -> tuple[Path, dict]:
    dist = tmp / "dist"
    make_pack(dist, tag=tag, **kw)
    man = m.build_manifest(dist, previous, carry, tag, url(tag), "0" * 40, "2026-12-20T19:00:00Z")
    m.write_outputs(dist, man)
    return dist, man


# ---------------------------------------------------------------------- contracts (verbatim copies)


def test_schema_copies_match_the_contract():
    assert (FOOD_DATA / "schema" / "SCHEMA_MAJOR").read_text().strip() == str(CONTRACT["schema_major"])
    for pack, sql in (("basis", "basis.sql"), ("off_at", "off.sql")):
        ddl = (FOOD_DATA / "schema" / sql).read_text(encoding="utf-8")
        assert not re.search(r"VIRTUAL\s+TABLE|fts[345]", ddl, re.I)
        con = sqlite3.connect(":memory:")
        con.executescript(ddl)
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert tables == set(CONTRACT["pack_tables"][pack])
        assert CONTRACT["pack_main_table"][pack] in tables
        cols = {r[1] for r in con.execute(f"PRAGMA table_info({CONTRACT['pack_main_table'][pack]})")}
        assert "search_text" in cols


def test_shared_vectors_are_the_app_contract():
    sv = json.loads((FOOD_DATA / "shared" / "search-vectors.json").read_text(encoding="utf-8"))
    assert sv["rule"] == CONTRACT["search_rule"] == "substr-v1"
    tv = json.loads((FOOD_DATA / "shared" / "test-vectors.json").read_text(encoding="utf-8"))
    assert {"norm", "gtin"} <= set(tv)


# ---------------------------------------------------------------------- test pack


def test_testpack_is_deterministic_and_valid(tmp_path):
    a = make_pack(tmp_path / "a")
    b = make_pack(tmp_path / "b")
    assert a.read_bytes() == b.read_bytes()
    meta = m.read_meta(a)
    assert meta["pack_kind"] == "fixture" and "-test" in meta["data_version"] and meta["licence"] == "CC-BY-4.0"
    assert set(CONTRACT["required_meta_keys"]) <= set(meta)
    assert m.pack_journal_mode(a) == "delete"
    assert m.pack_structure_problems(a, "basis", CONTRACT) == []
    con = sqlite3.connect(f"file:{a}?mode=ro", uri=True)
    names = [r[0] for r in con.execute("SELECT name FROM food ORDER BY rowid")]
    con.close()
    assert names and all(n.startswith("TEST ") for n in names)
    assert a.stat().st_size < 64 * 1024


# ---------------------------------------------------------------------- manifest build + gate 13


def test_build_manifest_and_gate13(tmp_path):
    dist, man = built(tmp_path)
    assert man["manifest_version"] == 1 and man["release_tag"] == "daten-2026-12-20-test1"
    (entry,) = man["packs"]
    assert entry["file"] == "basis-0.0.1-test.20261220.sqlite" and "/" not in entry["file"]
    assert entry["kind"] == "fixture" and entry["pack_release_tag"] == "daten-2026-12-20-test1"
    assert entry["sha256"] == m.sha256_file(dist / entry["file"]) and entry["bytes"] == (dist / entry["file"]).stat().st_size
    sums = (dist / "SHA256SUMS").read_text().splitlines()
    assert sums[0].endswith(f"  {entry['file']}") and any(s.endswith("  manifest.json") for s in sums)
    assert (dist / "REPORT.md").is_file()
    g = m.check_dir(dist)
    assert g.ok, g.problems


@pytest.mark.parametrize(
    "mutate, needle",
    [
        (lambda x: x["packs"][0].update(file="../basis.sqlite"), "kein relativer Paketname"),
        (lambda x: x["packs"][0].update(file="https://example.org/basis.sqlite"), "kein relativer Paketname"),
        (lambda x: x["packs"].append(dict(x["packs"][0])), "doppelt"),
        (lambda x: x["packs"][0].update(licence="ODbL-1.0"), "licence muss CC-BY-4.0"),
        (lambda x: x["packs"][0].update(bytes=0), "bytes ungültig"),
        (lambda x: x["packs"][0].update(sha256="A" * 64), "sha256 ungültig"),
        (lambda x: x.update(manifest_version=2), "manifest_version"),
        (lambda x: x.update(release_url="http://example.org/x"), "release_url"),
        (lambda x: x.update(release_tag="v1"), "release_tag"),
        (lambda x: x.update(packs=[]), "packs fehlt"),
        (lambda x: x["packs"][0].update(id="off_de"), "id unbekannt"),
    ],
)
def test_manifest_structure_rules(tmp_path, mutate, needle):
    _, man = built(tmp_path)
    bad = json.loads(json.dumps(man))
    mutate(bad)
    assert any(needle in p for p in m.check_manifest_object(bad)), m.check_manifest_object(bad)


def test_gate13_detects_file_problems(tmp_path):
    dist, man = built(tmp_path)
    f = dist / man["packs"][0]["file"]
    # sha / bytes mismatch
    data = f.read_bytes()
    f.write_bytes(data + b"\0")
    assert any("Bytes statt" in p or "sha256" in p for p in m.check_dir(dist).problems)
    f.write_bytes(data)
    # SHA256SUMS disagreeing with the manifest
    (dist / "SHA256SUMS").write_text(f"{'0' * 64}  {f.name}\n")
    assert any("SHA256SUMS" in p for p in m.check_dir(dist).problems)
    m.write_outputs(dist, man)
    assert m.check_dir(dist).ok
    # extra table / FTS table (licence separation, no FTS on web)
    con = sqlite3.connect(f)
    con.execute("CREATE TABLE product (gtin INTEGER)")
    con.commit()
    con.close()
    probs = m.pack_structure_problems(f, "basis", CONTRACT)
    assert any("Allowlist" in p for p in probs)
    # missing file
    f.unlink()
    assert any("fehlt" in p for p in m.check_dir(dist).problems)


def test_gate13_checks_meta_against_the_manifest(tmp_path):
    dist, man = built(tmp_path)
    man["packs"][0]["rows"] = 99
    (dist / "manifest.json").write_text(json.dumps(man))
    assert any("meta.rows" in p for p in m.check_dir(dist).problems)


def test_a_fixture_never_replaces_a_real_pack(tmp_path):
    real_prev = {"manifest_version": 1, "packs": [{"id": "basis", "schema": "1.0", "version": "1.0.0", "file": "basis-1.0.0.sqlite",
                                                    "bytes": 10, "sha256": "a" * 64, "rows": 1, "licence": "CC-BY-4.0", "kind": "release"}]}
    with pytest.raises(ValueError, match="echte Paket"):
        built(tmp_path, previous=real_prev)


def test_carry_over_of_packs_that_were_not_rebuilt(tmp_path):
    main_fd = tmp_path / "main-food-data"
    old = make_pack(main_fd, date="2026-12-01", tag="daten-2026-12-01", kind="release", version="1.0.0")
    old_entry = m.pack_entry(old)
    previous = {"manifest_version": 1, "release_tag": "daten-2026-12-01", "packs": [
        dict(old_entry, id="off_at", file="off_at-2026-12-01.sqlite"),  # pretend: an OFF pack (not rebuilt)
    ]}
    shutil.copyfile(old, main_fd / "off_at-2026-12-01.sqlite")
    dist = tmp_path / "dist"
    make_pack(dist, date="2026-12-08", tag="daten-2026-12-08", kind="release", version="1.1.0")
    man = m.build_manifest(dist, previous, main_fd, "daten-2026-12-08", url("daten-2026-12-08"), "0" * 40, "2026-12-08T13:00:00Z")
    files = [p["file"] for p in man["packs"]]
    assert files == ["basis-1.1.0.sqlite", "off_at-2026-12-01.sqlite"]
    assert (dist / "off_at-2026-12-01.sqlite").read_bytes() == old.read_bytes()  # self-contained release
    carried = man["packs"][1]
    assert carried["pack_release_tag"] == "daten-2026-12-01"
    # a carried file that does not match the previous manifest is refused
    (main_fd / "off_at-2026-12-01.sqlite").write_bytes(b"broken")
    (dist / "off_at-2026-12-01.sqlite").unlink()
    with pytest.raises(ValueError, match="passt nicht"):
        m.build_manifest(dist, previous, main_fd, "daten-2026-12-08", url("daten-2026-12-08"), "0" * 40, "2026-12-08T13:00:00Z")


def test_old_schema_major_is_offered_for_8_weeks(tmp_path):
    carry = tmp_path / "carry"
    old = make_pack(carry, date="2026-10-01", tag="daten-2026-10-01", kind="release", version="0.9.0")
    entry = dict(m.pack_entry(old), schema="0.9")
    prev = {"packs": [entry]}
    dist = tmp_path / "dist"
    make_pack(dist, date="2026-12-01", tag="daten-2026-12-01", kind="release", version="1.0.0")
    man = m.build_manifest(dist, prev, carry, "daten-2026-12-01", url("daten-2026-12-01"), "0" * 40, "2026-12-01T13:00:00Z")
    olds = [p for p in man["packs"] if p["schema"] == "0.9"]
    assert len(olds) == 1 and olds[0]["superseded_at"] == "2026-12-01T13:00:00Z"
    week7 = tmp_path / "dist7"
    make_pack(week7, date="2026-12-01", tag="daten-2026-12-01", kind="release", version="1.0.0")
    shutil.copyfile(old, week7 / "carry-check.tmp")  # unrelated files in dist/ are ignored
    mid = m.build_manifest(week7, man, carry, "daten-2027-01-19", url("daten-2027-01-19"), "0" * 40, "2027-01-19T13:00:00Z")
    assert [p["superseded_at"] for p in mid["packs"] if p["schema"] == "0.9"] == ["2026-12-01T13:00:00Z"]  # 49 days: still offered
    week8 = tmp_path / "dist8"
    make_pack(week8, date="2026-12-01", tag="daten-2026-12-01", kind="release", version="1.0.0")
    later = m.build_manifest(week8, mid, carry, "daten-2027-01-26", url("daten-2027-01-26"), "0" * 40, "2027-01-26T13:00:00Z")
    assert not [p for p in later["packs"] if p["schema"] == "0.9"]  # 56 days later it is gone


def test_files_to_keep():
    fx = lambda f, i="basis": {"id": i, "file": f, "kind": "fixture", "version": "0.0.1-test.1"}  # noqa: E731
    real = lambda f, i="basis": {"id": i, "file": f, "kind": "release", "version": "1.0.0"}  # noqa: E731
    assert m.files_to_keep({"packs": [fx("t2.sqlite")]}, {"packs": [fx("t1.sqlite")]}) == {"t2.sqlite", "t1.sqlite"}
    assert m.files_to_keep({"packs": [real("r1.sqlite")]}, {"packs": [fx("t1.sqlite")]}) == {"r1.sqlite"}
    assert m.files_to_keep({"packs": [real("r2.sqlite")]}, {"packs": [real("r1.sqlite")]}) == {"r2.sqlite", "r1.sqlite"}
    assert m.files_to_keep({"packs": [real("o.sqlite", "off_at")]}, {"packs": [fx("t1.sqlite")]}) == {"o.sqlite"}
    assert m.files_to_keep({"packs": [real("r2.sqlite")]}, {"packs": [{"id": "basis", "file": "../x.sqlite"}]}) == {"r2.sqlite"}


def test_release_tag_of():
    assert m.release_tag_of(url("daten-2026-12-20")) == "daten-2026-12-20"
    assert m.release_tag_of(url("daten-2026-12-20-test3")) == "daten-2026-12-20-test3"
    assert m.release_tag_of("https://example.org/x") is None and m.release_tag_of(None) is None


# ---------------------------------------------------------------------- release retention


def rel(i: int, tag: str, draft: bool = False) -> pr.Release:
    r = pr.parse_release({"id": i, "tag_name": tag, "created_at": f"{tag[6:16]}T13:00:00Z", "draft": draft})
    assert r is not None
    return r


def test_prune_plan_keeps_weekly_monthly_referenced_and_two_tests():
    today = dt.date(2027, 6, 7)
    weekly = [dt.date(2025, 1, 6) + dt.timedelta(weeks=k) for k in range(127)]  # Mondays up to 2027-06-07
    releases = [rel(i, f"daten-{d.isoformat()}") for i, d in enumerate(weekly)]
    releases += [rel(900, "daten-2027-06-01-test1"), rel(901, "daten-2027-06-02-test2"), rel(902, "daten-2027-06-03-test3")]
    releases += [rel(950, "daten-2027-06-07-2", draft=True)]
    referenced = {"daten-2025-02-10"}  # e.g. a basis pack still offered from an old release
    p = pr.plan(releases, referenced, today)
    keep = p["keep"]
    newest8 = [f"daten-{d.isoformat()}" for d in weekly[-8:]]
    assert all(t in keep for t in newest8)
    assert "daten-2025-02-10" in keep and "im Manifest" in keep["daten-2025-02-10"]
    # first release of each month within 24 months (2025-07 .. 2027-06)
    assert "daten-2025-07-07" in keep and "erstes des Monats" in keep["daten-2025-07-07"]
    assert "daten-2025-06-02" not in keep  # 24 months ago -> gone
    assert "daten-2025-07-14" not in keep  # second release of a month, not among the newest 8
    assert keep.get("daten-2027-06-03-test3") and keep.get("daten-2027-06-02-test2")
    assert "daten-2027-06-01-test1" in p["delete"]
    assert "daten-2027-06-07-2" not in p["delete"]  # drafts are never touched
    assert len(keep) == len(set(keep))


def test_prune_ignores_foreign_tags():
    assert pr.parse_release({"id": 1, "tag_name": "v1.0.0"}) is None
    assert pr.parse_release({"id": 2, "tag_name": "apk-2026-12-18"}) is None
    assert pr.parse_release({"id": 3, "tag_name": "daten-2026-13-01"}) is None
    r = pr.parse_release({"id": 4, "tag_name": "daten-2026-12-20-test12"})
    assert r is not None and r.is_test
    assert not pr.parse_release({"id": 5, "tag_name": "daten-2026-12-20-2"}).is_test


def test_referenced_tags_from_manifests():
    man = {"release_tag": "daten-2026-12-21", "packs": [{"pack_release_tag": "daten-2026-12-07"}, {"file": "x"}]}
    assert pr.referenced_tags([man, {"release_tag": "daten-2026-12-14"}]) == {"daten-2026-12-21", "daten-2026-12-07", "daten-2026-12-14"}
