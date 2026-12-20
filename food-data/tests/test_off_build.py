"""End-to-end build of off_at from a small synthetic Open Food Facts Parquet file (same column
shapes as the Hugging Face export per probe P1): selection, tiers, quality, stubs, dedup incl. the
UPC-E double entry, restricted-prefix codes, search_text, exact schema, determinism, budget
trimming (PLAN 5.5–5.10, PLAN-WEB 4.4/4.5). No network; needs duckdb + pyarrow (requirements.txt)."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from pathlib import Path

import pytest

pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")
pytest.importorskip("duckdb")

FOOD_DATA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FOOD_DATA / "pipeline"))
sys.path.insert(0, str(FOOD_DATA / "pipeline" / "off"))

import build_off_pack as b  # noqa: E402
import gates  # noqa: E402
import pack as packmod  # noqa: E402
from common.gtin import gs1_check_digit  # noqa: E402

LANG = pa.struct([("lang", pa.string()), ("text", pa.string())])
NUTR = pa.struct([
    ("name", pa.string()), ("value", pa.float32()), ("100g", pa.float32()), ("serving", pa.float32()), ("unit", pa.string()),
    ("prepared_value", pa.float32()), ("prepared_100g", pa.float32()), ("prepared_serving", pa.float32()), ("prepared_unit", pa.string()),
])
SCHEMA = pa.schema([
    ("code", pa.string()), ("product_name", pa.list_(LANG)), ("lang", pa.string()), ("brands", pa.string()),
    ("quantity", pa.string()), ("product_quantity", pa.string()), ("product_quantity_unit", pa.string()),
    ("serving_size", pa.string()), ("serving_quantity", pa.string()), ("nutrition_data_per", pa.string()),
    ("no_nutrition_data", pa.bool_()), ("schema_version", pa.int32()), ("countries_tags", pa.list_(pa.string())),
    ("stores_tags", pa.list_(pa.string())), ("last_modified_t", pa.int64()), ("unique_scans_n", pa.int32()),
    ("scans_n", pa.int32()), ("popularity_key", pa.int64()), ("completeness", pa.float32()),
    ("data_quality_errors_tags", pa.list_(pa.string())), ("states_tags", pa.list_(pa.string())),
    ("misc_tags", pa.list_(pa.string())), ("nutriments", pa.list_(NUTR)), ("obsolete", pa.bool_()),
])
T0 = 1_797_700_000  # 2026-12-19


def ean(body: str) -> str:
    return body + str(gs1_check_digit(body))


def nutr(kcal=250.0, fat=10.0, sat=4.0, carbs=30.0, sugars=10.0, protein=8.0, salt=1.0, fiber=None, **extra):
    vals = {"energy-kcal": kcal, "fat": fat, "saturated-fat": sat, "carbohydrates": carbs, "sugars": sugars, "proteins": protein,
            "salt": salt, "fiber": fiber, **{k.replace("_", "-"): v for k, v in extra.items()}}
    out = []
    for name, v in vals.items():
        if v is None:
            continue
        out.append({"name": name, "value": v, "100g": v, "serving": None, "unit": "kcal" if name == "energy-kcal" else "g",
                    "prepared_value": None, "prepared_100g": None, "prepared_serving": None, "prepared_unit": None})
    return out


def nutr_new(**vals):
    """Schema ≥ 1003 structs (aggregated_set: value NULL, as-sold per 100 g in `100g`, typed unit)."""
    out = []
    for name, v in vals.items():
        name = name.replace("_", "-")
        out.append({"name": name, "value": None, "100g": v, "serving": None, "unit": "kcal" if name == "energy-kcal" else "g",
                    "prepared_value": None, "prepared_100g": None, "prepared_serving": None, "prepared_unit": None})
    return out


ESTIMATE = dict(energy_kcal=522.6782, fat=29.13355, saturated_fat=3.2, carbohydrates=57.51237, sugars=3.0, proteins=6.52845, salt=1.2)


def product(code, name, countries=("en:austria",), brand="Testmarke", nutriments=None, **kw):
    row = {
        "code": code,
        "product_name": [{"lang": "main", "text": name}, {"lang": kw.pop("name_lang", "de"), "text": name}] if name else [],
        "lang": kw.pop("lang", "de"),
        "brands": brand,
        "quantity": kw.pop("quantity", "500 g"),
        "product_quantity": kw.pop("product_quantity", "500"),
        "product_quantity_unit": kw.pop("product_quantity_unit", "g"),
        "serving_size": kw.pop("serving_size", None),
        "serving_quantity": kw.pop("serving_quantity", None),
        "nutrition_data_per": kw.pop("nutrition_data_per", "100g"),
        "no_nutrition_data": kw.pop("no_nutrition_data", False),
        "schema_version": kw.pop("schema_version", 1002),
        "countries_tags": list(countries),
        "stores_tags": kw.pop("stores", None),
        "last_modified_t": kw.pop("last_modified_t", T0),
        "unique_scans_n": kw.pop("scans", 0),
        "scans_n": 0,
        "popularity_key": kw.pop("popularity_key", 0),
        "completeness": kw.pop("completeness", 0.5),
        "data_quality_errors_tags": kw.pop("dq", []),
        "states_tags": [],
        "misc_tags": [],
        "nutriments": nutr() if nutriments is None else nutriments,
        "obsolete": kw.pop("obsolete", False),
    }
    assert not kw, kw
    return row


def base_rows() -> list[dict]:
    rows = [
        product(ean("900123456789"), "Bio Vollmilch 3,5%", brand="NÖM", quantity="1 l", product_quantity="1000", product_quantity_unit="ml",
                nutriments=nutr(kcal=64, fat=3.5, sat=2.3, carbs=4.8, sugars=4.8, protein=3.3, salt=0.1), scans=40),
        product(ean("901000000001"), "Neapolitaner Schnitten", countries=("en:germany",), brand="Manner", scans=12),  # tier 2 by prefix
        product("20917920", "Griechisches Joghurt 2% Fett", brand="Milbona", nutriments=nutr(kcal=74, fat=2, sat=1.3, carbs=3.9, sugars=3.9, protein=10, salt=0.1)),
        product(ean("900000000002"), "Almdudler Kräuterlimonade", brand="Almdudler", quantity="0,5 l", product_quantity="500",
                product_quantity_unit="ml", nutriments=nutr(kcal=33, fat=0, sat=0, carbs=8.2, sugars=8.2, protein=0, salt=0)),
        product(ean("900000000003"), "KELLY'S CHIPS PAPRIKA", brand="Kelly's", nutriments=nutr(kcal=536, fat=33, sat=3, carbs=52, sugars=3, protein=6, salt=1.5)),
        product(ean("900000000004"), "Kelly's Chips Salz", brand="Kelly's"),
        product(ean("900000000005"), "Kelly's Erdnussflips", brand="Kelly's"),
        # tier 3: brand in ≥ 3 tier-1/2 products (Kelly's) / Austrian chain in stores_tags / no context
        product(ean("400000000006"), "Kelly's Tortilla Chips", countries=("en:germany",), brand="Kelly's", scans=5),
        product(ean("400000000007"), "Sonnenblumenöl", countries=("en:germany",), brand="Irgendwer", stores=["Billa Plus"], scans=1),
        product(ean("400000000008"), "Nur in Deutschland", countries=("en:germany",), brand="Irgendwer"),
        product(ean("400000000009"), "Ohne Eiweiß", countries=("en:germany",), brand="Kelly's", nutriments=nutr(protein=None)),
        # tier 3 never for own brands of chains without Austrian stores (even with an Austrian store tag),
        # and never with estimate-style values; tier 1 keeps such values with the warning bit
        product(ean("400000000020"), "REWE Beste Wahl Nudeln", countries=("en:germany",), brand="REWE Beste Wahl", stores=["Billa"]),
        product(ean("400000000021"), "Kelly's Geschätzt", countries=("en:germany",), brand="Kelly's", schema_version=1004,
                nutriments=nutr_new(**ESTIMATE)),
        product(ean("900000000022"), "Mohnflesserl geschätzt", brand="Ölz", schema_version=1004, nutriments=nutr_new(**ESTIMATE)),
        # stubs: tier 1 without nutrients / with implausible nutrients / no_nutrition_data
        product(ean("900000000010"), "Frische Semmel", nutriments=[]),
        product(ean("900000000011"), "Kaputte Werte", nutriments=nutr(kcal=2000)),
        product(ean("900000000012"), "Bergkäse am Stück", no_nutrition_data=True),
        # dropped
        product(ean("900000000013"), None),  # no name
        product("4006381333932", "Falsche Prüfziffer"),
        product("9783161484100", "Ein Buch"),
        product(ean("300000000014"), "Frankreich", countries=("en:france",)),  # not selected
        product(ean("900000000015"), "Veraltet", obsolete=True),  # not selected
        # GTIN-14 collision (13 vs 14 digits) and the UPC-E double entry of probe P2
        product("4006381333931", "Textmarker Kekse", countries=("en:germany",), brand="Kelly's", scans=1),
        product("04006381333931", "Textmarker Kekse (AT)", scans=50),
        product("04963406", "Coke Original Taste", brand="Coca-Cola", scans=3, nutriments=nutr(kcal=39, fat=0, sat=0, carbs=10.6, sugars=10.6, protein=0, salt=0)),
        product("0049000006346", "Coca cola can cokes LG", brand="Coca-Cola", scans=1, nutriments=nutr(kcal=42, fat=0, sat=0, carbs=10.6, sugars=10.6, protein=0, salt=0.01)),
        # near duplicates (same name, brand, kcal, quantity) and an English name
        product(ean("900000000016"), "Spar Vollkorn Toastbrot", brand="Spar"),
        product(ean("900000000017"), "Spar Vollkorn Toastbrot", brand="Spar"),
        product(ean("900000000018"), "Peanut Butter", brand="Spar", name_lang="en", lang="en"),
        # schema >= 1003: kJ only, sodium in mg
        product(ean("900000000019"), "Kernöl steirisch", brand="Spar", schema_version=1004, nutriments=[
            {"name": "energy-kj", "value": None, "100g": 3404.0, "serving": None, "unit": "kJ", "prepared_value": None, "prepared_100g": None, "prepared_serving": None, "prepared_unit": None},
            {"name": "fat", "value": None, "100g": 92.0, "serving": None, "unit": "g", "prepared_value": None, "prepared_100g": None, "prepared_serving": None, "prepared_unit": None},
            {"name": "carbohydrates", "value": None, "100g": 0.0, "serving": None, "unit": "g", "prepared_value": None, "prepared_100g": None, "prepared_serving": None, "prepared_unit": None},
            {"name": "proteins", "value": None, "100g": 0.0, "serving": None, "unit": "g", "prepared_value": None, "prepared_100g": None, "prepared_serving": None, "prepared_unit": None},
            {"name": "sodium", "value": None, "100g": 4.0, "serving": None, "unit": "mg", "prepared_value": None, "prepared_100g": None, "prepared_serving": None, "prepared_unit": None},
        ]),
    ]
    return rows


def write_parquet(path: Path, rows: list[dict]) -> Path:
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), path)
    return path


ENV = {
    "FOOD_DATE": "2026-12-21",
    "FOOD_BUILT_AT": "2026-12-21T13:52:10Z",
    "FOOD_RELEASE_TAG": "daten-2026-12-21",
    "FOOD_RELEASE_URL": "https://github.com/Weijulian/trainhard-web/releases/tag/daten-2026-12-21",
    "FOOD_PIPELINE_REPO": "https://github.com/Weijulian/trainhard-web",
    "FOOD_PIPELINE_COMMIT": "0" * 40,
    "DUCK_THREADS": "2",
    "DUCK_MEM": "1GB",
}


def run_build(tmp: Path, rows: list[dict], monkeypatch, heads: list[str] | None = None, budget: int | None = None, name: str = "b") -> Path:
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    root = tmp / name
    work, dist, out = root / "work", root / "dist", root / "out"
    work.mkdir(parents=True)
    src = write_parquet(work / "food.parquet", rows)
    (work / "source.json").write_text(json.dumps({"hf_repo": "openfoodfacts/product-database", "hf_sha": "f" * 40, "file": "food.parquet",
                                                  "bytes": src.stat().st_size, "sha256": "0" * 64}), encoding="utf-8")
    hp = root / "heads.txt"
    hp.write_text("\n".join(heads if heads is not None else ["milch", "ol", "brot", "chips", "limonade"]) + "\n", encoding="utf-8")
    args = ["--in", str(src), "--source", str(work / "source.json"), "--duckdb", str(work / "off.duckdb"), "--out", str(dist),
            "--report-dir", str(out / "off_at"), "--heads", str(hp)]
    if budget:
        args += ["--budget-bytes", str(budget)]
    assert b.main(args) == 0
    return dist / "off_at-2026-12-21.sqlite"


def q(path: Path, sql: str, *args):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    try:
        tmp = tmp_path_factory.mktemp("offbuild")
        p = run_build(tmp, base_rows(), mp)
        yield p
    finally:
        mp.undo()


def test_pack_matches_the_frozen_ddl_exactly(built):
    want = gates.ddl_objects((FOOD_DATA / "schema" / "off.sql").read_text(encoding="utf-8"))
    assert gates.pack_objects(built) == want
    assert q(built, "PRAGMA journal_mode")[0][0] == "delete"
    assert q(built, "PRAGMA page_size")[0][0] == 4096
    assert q(built, "PRAGMA integrity_check")[0][0] == "ok"


def test_meta(built):
    meta = dict(q(built, "SELECT key, value FROM meta"))
    contract = json.loads((FOOD_DATA / "schema" / "contract.json").read_text(encoding="utf-8"))
    assert set(contract["required_meta_keys"]) <= set(meta)
    assert meta["pack_id"] == "off_at" and meta["licence"] == "ODbL-1.0" and meta["contents_licence"] == "DbCL-1.0"
    assert meta["attribution_de"] == "Produktdaten: © Open Food Facts-Mitwirkende · Lizenz: ODbL"
    assert meta["search_rule"] == "substr-v1" and meta["pack_kind"] == "release" and meta["data_version"] == "2026-12-21"
    assert meta["source_snapshot"].endswith("@" + "f" * 40 + "/food.parquet")
    assert "tokenizer" not in meta
    assert int(meta["rows"]) == q(built, "SELECT count(*) FROM product")[0][0]
    tiers = json.loads(meta["rows_by_tier"])
    assert tiers["stub"] == q(built, "SELECT count(*) FROM product_stub")[0][0]


def by_gtin(built, gtin: int) -> dict | None:
    con = sqlite3.connect(f"file:{built}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        r = con.execute("SELECT * FROM product WHERE gtin = ?", (gtin,)).fetchone()
        return dict(r) if r else None
    finally:
        con.close()


def test_tiers_and_selection(built):
    assert by_gtin(built, int(ean("900123456789")))["tier"] == 1
    assert by_gtin(built, int(ean("901000000001")))["tier"] == 2
    assert by_gtin(built, int(ean("400000000006")))["tier"] == 3  # brand of ≥ 3 tier-1/2 products
    assert by_gtin(built, int(ean("400000000007")))["tier"] == 3  # Austrian chain (Billa Plus)
    for code in ("400000000008", "400000000009", "400000000020", "400000000021", "300000000014", "900000000015", "900000000013"):
        assert by_gtin(built, int(ean(code))) is None, code
    assert by_gtin(built, 4006381333932) is None and by_gtin(built, 9783161484100) is None


def test_restricted_prefix_code_kept(built):
    r = by_gtin(built, 20917920)
    assert r is not None and r["name"] == "Griechisches Joghurt 2% Fett" and r["brand"] == "Milbona"
    assert gates.ean8_2_count(built) == 1


def test_stubs(built):
    stubs = {g: n for g, n in q(built, "SELECT gtin, name FROM product_stub")}
    assert stubs == {int(ean("900000000010")): "Frische Semmel", int(ean("900000000011")): "Kaputte Werte",
                     int(ean("900000000012")): "Bergkäse am Stück"}


def test_dedup_gtin14_and_upce(built):
    r = by_gtin(built, 4006381333931)
    assert r["name"] == "Textmarker Kekse (AT)" and r["tier"] == 1  # winner by q/scans, best tier of the key
    upce = by_gtin(built, 49000006346)
    assert upce is not None and upce["name"] == "Coke Original Taste"  # 3 scans beat 1, equal q
    assert by_gtin(built, 4963406) is None  # one key: the expanded GTIN


def test_values_flags_search_text_groups(built):
    m = by_gtin(built, int(ean("900123456789")))
    assert (m["kcal_x10"], m["fat_dg"], m["protein_dg"], m["salt_mg"], m["basis"]) == (640, 35, 33, 100, 1)
    assert m["search_text"] == "bio vollmilch 3 5 nom milch"
    assert m["pop"] == round(20 * __import__("math").log1p(40)) and m["package_qty"] == 1000.0
    assert m["img"] is None and m["flags"] == 0
    k = by_gtin(built, int(ean("900000000003")))
    assert k["name"] == "Kelly's Chips Paprika"  # shouting name title-cased
    oil = by_gtin(built, int(ean("900000000019")))
    assert oil["kcal_x10"] == round(3404 / 4.184 * 10) and oil["flags"] & 1 and oil["salt_mg"] == 10
    en = by_gtin(built, int(ean("900000000018")))
    assert en["flags"] & 64
    g1, g2 = by_gtin(built, int(ean("900000000016"))), by_gtin(built, int(ean("900000000017")))
    assert g1["grp"] is not None and g1["grp"] == g2["grp"]
    assert m["grp"] is None
    est = by_gtin(built, int(ean("900000000022")))
    assert est["tier"] == 1 and est["flags"] & 16 and est["kcal_x10"] == 5227


def test_foreign_retail_brands():
    import rows as rowmod

    for nb in ("edeka", "rewe beste wahl", "k classic", "ja", "gut gunstig", "migros bio", "coop naturaplan", "hacendado"):
        assert rowmod.foreign_retail_brand(nb), nb
    for nb in ("ja naturlich", "spar", "hofer", "milbona", "lidl", "dm bio", "penny", "jaffa", "realfood", "cooper", "", "rewel"):
        assert not rowmod.foreign_retail_brand(nb), nb


def test_build_is_deterministic(built, tmp_path, monkeypatch):
    again = run_build(tmp_path, base_rows(), monkeypatch, name="again")
    assert hashlib.sha256(again.read_bytes()).hexdigest() == hashlib.sha256(built.read_bytes()).hexdigest()


def test_report_files(built):
    out = built.parent.parent / "out" / "off_at"
    part = (out / "REPORT-part.md").read_text(encoding="utf-8")
    assert "## off_at" in part and "UPC-E" in part and "Open Food Facts-Mitwirkende" in part
    info = json.loads((out / "build.json").read_text(encoding="utf-8"))
    assert info["dedup"]["upce_pairs"] == 1 and info["summary"]["ean8_2"] == 1
    assert info["stage"]["drops"]["tier3_foreign_brand"] == 1 and info["stage"]["drops"]["tier3_estimate_like"] == 1
    assert info["stage"]["foreign_brands_top"] == [["rewe beste wahl", 1]] and info["stage"]["estimate_like_by_tier"] == {"1": 1}
    assert "Kette ohne Filialen in Österreich: rewe beste wahl (1)" in part
    assert (out / "sample.tsv").read_text(encoding="utf-8").startswith("gtin\tname")
    assert "units" in json.loads((out / "diagnostics.json").read_text(encoding="utf-8"))


def test_gates_pass_on_the_synthetic_pack(built, tmp_path, monkeypatch):
    monkeypatch.setattr(gates, "MIN_TIER1", 1)
    monkeypatch.setenv("FOOD_DATE", "2026-12-21")
    monkeypatch.delenv("FOOD_KNOWN_CODES", raising=False)
    out = tmp_path / "out"
    rc = gates.main([str(built.parent), "--out", str(out), "--golden", str(tmp_path / "fehlt.tsv")])
    res = json.loads((out / "gates.json").read_text(encoding="utf-8"))
    st = {(r["gate"], r["pack"]): r["status"] for r in res["results"]}
    assert rc == 0, res
    assert st[("6", "-")] == "skip" and st[("4", "off_at")] == "skip" and st[("5", "basis")] == "skip"
    for gate in ("1", "2", "3", "7", "8", "9", "11"):
        assert st[(gate, "off_at")] == "pass", gate
    report = (built.parent / "REPORT.md").read_text(encoding="utf-8")
    assert report.startswith(gates.REPORT_MARK) and "## Qualitäts-Gates" in report and "## off_at" not in report  # no out/ part here


# ------------------------------------------------------------------ budget trimming


def many_tier3(n: int) -> list[dict]:
    rows = [product(ean(f"9000000{i:05d}"), f"Kelly's Produkt {i}", brand="Kelly's") for i in range(3)]
    for i in range(n):
        rows.append(product(ean(f"40{i:010d}"), f"Deutsches Produkt Nummer {i} mit etwas längerem Namen", countries=("en:germany",),
                            brand="Kelly's", scans=i % 50, completeness=(i % 10) / 10))
    return rows


def test_budget_trims_tier3_by_pop_then_q(tmp_path, monkeypatch):
    rows = many_tier3(1500)
    full = run_build(tmp_path, rows, monkeypatch, name="full")
    full_bytes = full.stat().st_size
    budget = full_bytes - 40_000
    trimmed = run_build(tmp_path, rows, monkeypatch, budget=budget, name="trim")
    assert trimmed.stat().st_size <= budget
    kept = q(trimmed, "SELECT pop FROM product WHERE tier = 3")
    dropped_pop = {r[0] for r in q(full, "SELECT pop FROM product WHERE tier = 3")} - set()
    assert 0 < len(kept) < 1500
    assert min(p for (p,) in kept) >= min(dropped_pop)
    # every dropped row has a pop ≤ the smallest kept pop
    all_rows = {g: p for g, p in q(full, "SELECT gtin, pop FROM product WHERE tier = 3")}
    kept_g = {g for (g,) in q(trimmed, "SELECT gtin FROM product WHERE tier = 3")}
    min_kept = min(all_rows[g] for g in kept_g)
    assert all(all_rows[g] <= min_kept for g in set(all_rows) - kept_g)
    assert q(trimmed, "SELECT count(*) FROM product WHERE tier < 3")[0][0] == q(full, "SELECT count(*) FROM product WHERE tier < 3")[0][0]


def test_tiers_1_and_2_alone_over_the_limit_fail(tmp_path):
    base = [{"gtin": i, "name": "x" * 50, "brand": None, "quantity": None, "basis": 0, "kcal_x10": 1, "tier": 1, "q": 1, "pop": 0,
             "flags": 0, "search_text": "x" * 50, "nkey": str(i), "completeness": 0.0, "popularity_key": 0} for i in range(1, 2000)]
    with pytest.raises(SystemExit):
        packmod.fit(tmp_path / "p.sqlite", base, [dict(base[0], gtin=10**9)], [], lambda p, s: {"rows": str(len(p))}, hash, budget=50_000, tier12_limit=60_000)
