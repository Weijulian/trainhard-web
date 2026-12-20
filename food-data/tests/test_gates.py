"""Gates 1–11 (gates.py, PLAN 5.10 as amended by PLAN-WEB 6.4) on small hand-made packs: each gate
passes on a sound pack and fails on the defect it exists for. No network."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

FOOD_DATA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FOOD_DATA / "pipeline"))
sys.path.insert(0, str(FOOD_DATA / "pipeline" / "off"))

import gates  # noqa: E402
import pack as packmod  # noqa: E402
from common.gtin import gs1_check_digit  # noqa: E402
from common.search import product_search_text  # noqa: E402

DATE = "2026-12-21"


def ean(body: str) -> int:
    return int(body + str(gs1_check_digit(body)))


def off_meta(rows: int, tiers: dict, date: str = DATE, **over) -> dict:
    m = {
        "schema_version": "1.0", "pack_id": "off_at", "data_version": date, "built_at": f"{date}T13:52:10Z",
        "licence": "ODbL-1.0", "licence_url": "https://opendatacommons.org/licenses/odbl/1-0/", "contents_licence": "DbCL-1.0",
        "attribution_de": "Produktdaten: © Open Food Facts-Mitwirkende · Lizenz: ODbL", "source": "Open Food Facts",
        "source_url": "https://world.openfoodfacts.org", "source_snapshot": "x", "source_max_last_modified": f"{date}T05:00:00Z",
        "release_url": "https://github.com/Weijulian/trainhard-web/releases/tag/daten-" + date, "pipeline_repo": "r", "pipeline_commit": "c",
        "rows": str(rows), "rows_by_tier": json.dumps(tiers, sort_keys=True), "search_rule": "substr-v1", "pack_kind": "release",
    }
    m.update(over)
    return {k: v for k, v in m.items() if v is not None}


def prod(gtin: int, name: str, tier: int = 1, brand: str | None = None, **over) -> dict:
    p = {"gtin": gtin, "name": name, "brand": brand, "quantity": None, "basis": 0, "package_qty": None, "serving_qty": None,
         "serving_label": None, "kcal_x10": 500, "fat_dg": 10, "sat_fat_dg": 5, "carbs_dg": 100, "sugars_dg": 50, "fiber_dg": None,
         "protein_dg": 30, "salt_mg": 100, "tier": tier, "q": 80, "pop": 10, "grp": None, "flags": 0, "img": None,
         "last_modified": 1_797_700_000, "search_text": product_search_text(name, brand, ["milch"])}
    p.update(over)
    return p


def make_off(d: Path, n_t1: int = 20, ean8_2: int = 3, date: str = DATE, **meta_over) -> Path:
    products = [prod(ean(f"900000000{i:03d}"), f"Vollmilch {i}" if i % 3 else f"Joghurt {i}") for i in range(n_t1)]
    products += [prod(ean(f"2000{i:03d}"), f"Manner Schnitten {i}", tier=2, brand="Manner") for i in range(ean8_2)]
    products += [prod(ean(f"400000000{i:03d}"), f"Produkt {i}", tier=3) for i in range(5)]
    stubs = [{"gtin": ean("900000009999"), "name": "Stub", "brand": None, "quantity": None, "last_modified": None}]
    tiers = {"1": n_t1, "2": ean8_2, "3": 5, "stub": 1}
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"off_at-{date}.sqlite"
    packmod.write_pack(path, products, stubs, off_meta(len(products), tiers, date, **meta_over))
    return path


def make_basis(d: Path, version: str = "1.0.0", rows: int = 1200) -> Path:
    path = d / f"basis-{version}.sqlite"
    con = sqlite3.connect(path, isolation_level=None)
    con.execute("PRAGMA page_size = 4096")
    con.execute("PRAGMA journal_mode = DELETE")
    con.executescript((FOOD_DATA / "schema" / "basis.sql").read_text(encoding="utf-8"))
    con.execute("BEGIN")
    con.execute("INSERT INTO source VALUES ('bls', 'BLS 4.0', '4.0', 'CC-BY-4.0', 'u', 'BLS 4.0, © Max Rubner-Institut', NULL)")
    names = ["Semmel", "Paradeiser roh", "Topfen mager", "Erdäpfel gekocht", "Bergkäse"]
    for i in range(rows):
        n = names[i % len(names)] + f" {i}"
        con.execute(
            "INSERT INTO food (rowid, id, name, grp, basis, kcal, rank, source_id, search_text) VALUES (?, ?, ?, 'X', 0, 100, ?, 'bls', ?)",
            (i + 1, f"B{i:05d}", n, i % 100, gates.norm(n)),
        )
    con.execute("INSERT INTO synonym VALUES (1, 'paradeiser', NULL), (1, 'tomate', NULL)")
    meta = {"schema_version": "1.0", "pack_id": "basis", "data_version": version, "built_at": f"{DATE}T13:52:10Z", "licence": "CC-BY-4.0",
            "licence_url": "u", "attribution_de": "Nährwerte: BLS 4.0, © Max Rubner-Institut, CC BY 4.0", "source": "BLS 4.0",
            "rows": str(rows), "search_rule": "substr-v1", "pack_kind": "release"}
    for k in sorted(meta):
        con.execute("INSERT INTO meta VALUES (?, ?)", (k, meta[k]))
    con.execute("COMMIT")
    con.execute("VACUUM")
    con.close()
    return path


def run(dist: Path, tmp: Path, monkeypatch, prev: Path | None = None, golden: Path | None = None) -> tuple[int, dict]:
    monkeypatch.setenv("FOOD_DATE", DATE)
    monkeypatch.setattr(gates, "MIN_TIER1", 10)
    out = tmp / "out"
    args = [str(dist), "--out", str(out), "--golden", str(golden or tmp / "keine-golden.tsv")]
    if prev:
        args += ["--previous-manifest", str(prev)]
    rc = gates.main(args)
    res = json.loads((out / "gates.json").read_text(encoding="utf-8"))
    return rc, {(r["gate"], r["pack"]): r for r in res["results"]} | {"_golden": res["golden"]}


def write_manifest(site: Path, packs: list[Path], kind: str = "release") -> Path:
    entries = []
    for p in packs:
        m = gates.meta_of(p)
        entries.append({"id": m["pack_id"], "schema": "1.0", "version": m["data_version"], "file": p.name, "bytes": p.stat().st_size,
                        "sha256": "0" * 64, "rows": int(m["rows"]), "licence": m["licence"], "kind": kind})
    path = site / "manifest.json"
    path.write_text(json.dumps({"manifest_version": 1, "packs": entries}), encoding="utf-8")
    return path


def test_sound_packs_pass(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    make_off(dist)
    make_basis(dist)
    rc, r = run(dist, tmp_path, monkeypatch)
    assert rc == 0
    for key in [("1", "off_at"), ("2", "off_at"), ("2", "basis"), ("3", "off_at"), ("5", "off_at"), ("5", "basis"), ("7", "off_at"),
                ("7", "basis"), ("8", "off_at"), ("8", "basis"), ("9", "off_at"), ("9", "basis"), ("10", "-"), ("11", "off_at")]:
        assert r[key]["status"] == "pass", (key, r[key])
    assert r[("6", "-")]["status"] == "skip" and r[("4", "off_at")]["status"] == "skip"
    assert "„paradeiser“" in r[("5", "basis")]["detail"]


def test_gate9_extra_column_index_or_fts_fail(tmp_path, monkeypatch):
    for i, sql in enumerate(["ALTER TABLE product ADD COLUMN bls_code TEXT", "CREATE INDEX product_name ON product(name)",
                             "CREATE VIRTUAL TABLE product_fts USING fts5(name)"]):
        dist = tmp_path / f"d{i}"
        p = make_off(dist)
        con = sqlite3.connect(p)
        try:
            con.execute(sql)
        except sqlite3.OperationalError as e:
            pytest.skip(f"SQLite ohne fts5: {e}")
        con.commit()
        con.close()
        rc, r = run(dist, tmp_path / f"o{i}", monkeypatch)
        assert rc == 1 and r[("9", "off_at")]["status"] == "fail", sql


def test_gate8_budget(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    make_off(dist)
    monkeypatch.setitem(gates.BUDGET, "off_at", 1000)
    rc, r = run(dist, tmp_path, monkeypatch)
    assert rc == 1 and r[("8", "off_at")]["status"] == "fail"


def test_gate7_meta_journal_and_kind(tmp_path, monkeypatch):
    dist = tmp_path / "a"
    make_off(dist, attribution_de=None)
    rc, r = run(dist, tmp_path / "oa", monkeypatch)
    assert rc == 1 and "attribution_de" in r[("7", "off_at")]["detail"]
    dist = tmp_path / "b"
    make_off(dist, pack_kind="fixture")
    rc, r = run(dist, tmp_path / "ob", monkeypatch)
    assert rc == 1 and "pack_kind" in r[("7", "off_at")]["detail"]
    dist = tmp_path / "c"
    p = make_off(dist)
    con = sqlite3.connect(p)
    con.execute("PRAGMA journal_mode = WAL")
    con.close()
    rc, r = run(dist, tmp_path / "oc", monkeypatch)
    assert rc == 1 and "journal_mode" in r[("7", "off_at")]["detail"]


def test_gates_2_and_11_against_the_previous_release(tmp_path, monkeypatch):
    site = tmp_path / "site"
    prev = make_off(site, n_t1=20, ean8_2=10, date="2026-12-14", source_max_last_modified="2026-12-14T05:00:00Z")
    man = write_manifest(site, [prev])
    dist = tmp_path / "dist"
    make_off(dist, n_t1=12, ean8_2=3)  # tier 1: 60 %, EAN-8 2…: 30 %
    rc, r = run(dist, tmp_path, monkeypatch, prev=man)
    assert rc == 1
    assert r[("2", "off_at")]["status"] == "fail" and "Stufe 1" in r[("2", "off_at")]["detail"]
    assert r[("11", "off_at")]["status"] == "fail" and "30 %" in r[("11", "off_at")]["detail"]
    ok = tmp_path / "ok"
    make_off(ok, n_t1=20, ean8_2=10)
    rc, r = run(ok, tmp_path / "o2", monkeypatch, prev=man)
    assert rc == 0, r


def test_fixture_packs_of_the_previous_manifest_are_ignored(tmp_path, monkeypatch):
    site = tmp_path / "site"
    prev = make_off(site, n_t1=200, date="2026-12-14")
    man = write_manifest(site, [prev], kind="fixture")
    dist = tmp_path / "dist"
    make_off(dist)
    rc, r = run(dist, tmp_path, monkeypatch, prev=man)
    assert rc == 0 and "erster Stand" in r[("2", "off_at")]["detail"]


def test_gate11_without_restricted_codes_fails(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    make_off(dist, ean8_2=0)
    rc, r = run(dist, tmp_path, monkeypatch)
    assert rc == 1 and r[("11", "off_at")]["status"] == "fail"


def test_gate1_freshness(tmp_path, monkeypatch):
    for days, status in ((5, "pass"), (15, "warn"), (40, "fail")):
        import datetime as dt

        d = (dt.date.fromisoformat(DATE) - dt.timedelta(days=days)).isoformat()
        dist = tmp_path / f"d{days}"
        make_off(dist, source_max_last_modified=f"{d}T00:00:00Z")
        _, r = run(dist, tmp_path / f"o{days}", monkeypatch)
        assert r[("1", "off_at")]["status"] == status, days


def test_gate4_known_codes_reports_only_the_share(tmp_path, monkeypatch, capsys):
    dist = tmp_path / "dist"
    make_off(dist)
    secret = f"{ean('900000000003')}\n{ean('2000001'):08d}\n4006381333931\n"  # 2 of 3 in the pack (8-digit typed → EAN-8 key)
    monkeypatch.setenv("FOOD_KNOWN_CODES", secret)
    rc, r = run(dist, tmp_path, monkeypatch)
    out = capsys.readouterr().out
    assert r[("4", "off_at")]["status"] == "warn" and "2 von 3" in r[("4", "off_at")]["detail"] and "67 %" in r[("4", "off_at")]["detail"]
    assert rc == 0  # a warning, never a failure
    for code in secret.split():
        assert code not in out
        assert code not in (dist / "REPORT.md").read_text(encoding="utf-8")


def test_gate5_smoke_fails_without_hits(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    p = make_off(dist)
    con = sqlite3.connect(p)
    con.execute("UPDATE product SET search_text = 'nichts'")
    con.commit()
    con.close()
    rc, r = run(dist, tmp_path, monkeypatch)
    assert rc == 1 and r[("5", "off_at")]["status"] == "fail"


def test_gate6_golden_recall(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    make_off(dist)
    make_basis(dist)
    golden = tmp_path / "golden-search.tsv"
    golden.write_text(
        "# Golden-Set\nquery\texpected\tsplit\n"
        "tomate\tbasis:B00001\tdev\n"          # synonym of paradeiser (basis synonym table)
        f"vollmilch\toff_at:{ean('900000000001')}\tholdout\n"
        f"joghurt\t{ean('900000000000')} | {ean('900000000003')}\tdev\n"
        "semmel\tbasis:B00000\tholdout\n"
        "gibtsnicht\tbasis:B00002\tdev\n"
        "unbekannt\tbasis:XYZ\tdev\n",
        encoding="utf-8",
    )
    rc, r = run(dist, tmp_path, monkeypatch, golden=golden)
    g6 = r[("6", "-")]
    assert g6["status"] == "fail" and r["_golden"]["found"] == 4 and r["_golden"]["total"] == 5 and r["_golden"]["skipped"] == 1
    assert "gibtsnicht" in g6["detail"]
    monkeypatch.setattr(gates, "RECALL_MIN", 0.8)
    rc, r = run(dist, tmp_path / "o2", monkeypatch, golden=golden)
    assert r[("6", "-")]["status"] == "pass"


def test_golden_parser_rejects_a_file_without_columns(tmp_path):
    p = tmp_path / "g.tsv"
    p.write_text("a\tb\nx\ty\n", encoding="utf-8")
    with pytest.raises(ValueError):
        gates.parse_golden(p)


def test_report_merges_builder_report_and_parts(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    make_off(dist)
    (dist / "REPORT.md").write_text("## basis – Bericht des Basis-Builds\n", encoding="utf-8")
    part = tmp_path / "out" / "off_at"
    part.mkdir(parents=True)
    (part / "REPORT-part.md").write_text("## off_at – Teil\n", encoding="utf-8")
    run(dist, tmp_path, monkeypatch)
    text = (dist / "REPORT.md").read_text(encoding="utf-8")
    assert text.index("## Qualitäts-Gates") < text.index("## basis – Bericht") < text.index("## off_at – Teil")
    run(dist, tmp_path, monkeypatch)  # a second run does not nest its own report
    assert (dist / "REPORT.md").read_text(encoding="utf-8").count("## Qualitäts-Gates") == 1
