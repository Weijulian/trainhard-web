"""Basis pack (B3/D2) and curated layer (B4/D3): BLS header assertions, strict cell parsing, errata,
Atwater plausibility, dish computation, curated format lint (on the real files), golden-set format,
search_text, and the pack writer against the frozen DDL (schema exactness, determinism, meta).
Small synthetic inputs only – the real BLS file is downloaded and checked on the runner."""
from __future__ import annotations

import copy
import io
import json
import re
import sqlite3
import sys
from pathlib import Path

import pytest

FOOD_DATA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FOOD_DATA / "pipeline"))

from basis import bls_reader, bls_source, curated, dishes, errata, golden, searchtext  # noqa: E402
from basis import build_basis as bb  # noqa: E402

CURATED = FOOD_DATA / "basis" / "curated"
GOLDEN = FOOD_DATA / "shared" / "golden-search.tsv"
HEADS = FOOD_DATA / "shared" / "heads.txt"


# --------------------------------------------------------------------------------------------
# synthetic BLS input


def header() -> list[str]:
    cols = [bls_reader.CODE_COL, bls_reader.NAME_COL, bls_reader.NAME_EN_COL]
    for title in bls_reader.COLUMNS.values():
        cols += [title, f"{title.split(' ')[0]} Datenherkunft", f"{title.split(' ')[0]} Referenz"]
    return cols + [bls_reader.NOTE_COL]


def values(kcal=100.0, prot=5.0, fat=2.0, cho=15.0, fib=1.0, alc=0.0, **extra) -> dict:
    v = {k: 0.0 for k in bls_reader.COLUMNS}
    v.update(ENERCC=kcal, ENERCJ=round(kcal * 4.184, 1), PROT625=prot, FAT=fat, CHO=cho, FIBT=fib, ALC=alc,
             OLSAC=0.0, SUGAR=1.0, FASAT=0.5, NACL=0.1, NA=40.0, WATER=70.0)
    v.update(extra)
    return v


def row(code: str, name: str, v: dict, note: str = "") -> list:
    out: list = [code, name, name + " (en)"]
    for comp in bls_reader.COLUMNS:
        out += [v.get(comp), "", ""]
    return out + [note]


def workbook_bytes(rows: list[list]) -> bytes:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(header())
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def food(code: str, name: str, **kw) -> bls_reader.BlsFood:
    return bls_reader.BlsFood(code, name, name, values(**kw), "", {})


# --------------------------------------------------------------------------------------------
# header assertions and cell parsing


def test_header_accepts_the_expected_columns():
    idx = bls_reader.check_header(header())
    assert idx["code"] == 0 and idx["name"] == 1 and idx["name_en"] == 2
    assert set(bls_reader.COLUMNS) <= set(idx)


def test_header_lists_every_missing_or_renamed_column():
    h = header()
    h[h.index(bls_reader.COLUMNS["ENERCC"])] = "ENERCC Energie [kcal]"          # renamed
    h.remove(bls_reader.COLUMNS["FOL"])                                          # missing
    with pytest.raises(bls_reader.HeaderError) as e:
        bls_reader.check_header(h)
    msg = str(e.value)
    assert "ENERCC" in msg and "FOL" in msg and "gefunden" in msg


def test_header_requires_code_and_names_first():
    h = header()
    h[0], h[1] = h[1], h[0]
    with pytest.raises(bls_reader.HeaderError, match="erste Spalten"):
        bls_reader.check_header(h)


@pytest.mark.parametrize("raw,val,marker", [
    (12.5, 12.5, None), ("3,25", 3.25, None), ("TR", 0.0, "TR"), ("-", None, "-"),
    ("<LOD", None, "<LOD"), ("<LOQ", None, "<LOQ"), ("<LOD or <LOQ", None, "<LOD or <LOQ"), (None, None, ""),
])
def test_cell_values(raw, val, marker):
    v, m = bls_reader.parse_value(raw, "t")
    assert v == val
    assert (m or "") == (marker or "")


def test_unknown_cell_marker_stops_the_build():
    with pytest.raises(bls_reader.ValueFormatError):
        bls_reader.parse_value("n.a.", "Zeile 2 X")


def test_read_workbook_roundtrip_and_strict_codes():
    data = workbook_bytes([row("B511000", "Weizenbrötchen", values(280, 9, 1.5, 55, 3)),
                           row("M111300", "Vollmilch frisch", values(62, 3.4, 3.5, 4.8, 0), "Hinweis")])
    foods = bls_reader.read_workbook(data)
    assert [f.code for f in foods] == ["B511000", "M111300"]
    assert foods[0].values["ENERCC"] == 280 and foods[1].note == "Hinweis"
    with pytest.raises(bls_reader.ValueFormatError, match="Format"):
        bls_reader.read_workbook(workbook_bytes([row("B5110", "kaputt", values())]))
    with pytest.raises(bls_reader.ValueFormatError, match="doppelt"):
        bls_reader.read_workbook(workbook_bytes([row("B511000", "a", values()), row("B511000", "b", values())]))


def test_row_count_window():
    with pytest.raises(bls_reader.HeaderError, match="erwartet 7000"):
        bls_reader.check_row_count([food("B511000", "x")])


# --------------------------------------------------------------------------------------------
# errata and Atwater


ERRATA = errata.load(FOOD_DATA / "basis" / "errata" / "bls40-2026-08.toml")


def test_errata_file_pins_the_source_and_the_anchovy_codes():
    sha = bls_source.pinned_sha256(FOOD_DATA / "basis" / "bls" / "SOURCE.md")
    assert re.fullmatch(r"[0-9a-f]{64}", sha) and ERRATA["source_sha256"] == sha
    assert ERRATA["olsac_energy"] == {"kcal_per_g": 2.0, "kj_per_g": 8.0, "expected_foods": 411}
    codes = ERRATA["drop_values"][0]["codes"]
    assert len(codes) == 7 and len(set(codes)) == 7
    assert {"FAT", "ENERCC", "ENERCJ"} <= set(ERRATA["drop_values"][0]["components"])


def test_errata_olsac_energy_and_dropped_values():
    e = copy.deepcopy(ERRATA)
    e["olsac_energy"]["expected_foods"] = 1
    e["drop_values"][0]["codes"] = ["T104100"]
    foods = [food("H725100", "Linse reif", kcal=323, OLSAC=3.0), food("T104100", "Sardelle roh"), food("B511000", "Brötchen")]
    kj = foods[0].values["ENERCJ"]
    res = errata.apply(foods, e, e["source_sha256"])
    assert res.olsac_corrected == 1
    assert foods[0].values["ENERCC"] == pytest.approx(317.0)
    assert foods[0].values["ENERCJ"] == pytest.approx(kj - 24.0)
    assert res.excluded == ["T104100"] and foods[1].values["FAT"] is None


def test_errata_count_mismatch_and_wrong_source_stop_the_build():
    foods = [food("H725100", "Linse reif", OLSAC=3.0)]
    with pytest.raises(errata.ErrataError, match="erwartet 411"):
        errata.apply(foods, {"olsac_energy": ERRATA["olsac_energy"]})
    with pytest.raises(errata.ErrataError, match="sha256"):
        errata.apply(foods, ERRATA, "0" * 64)
    with pytest.raises(errata.ErrataError, match="nicht im BLS"):
        errata.apply([food("B511000", "x")], {"drop_values": ERRATA["drop_values"]})


def test_atwater():
    ok = values(kcal=4 * 10 + 4 * 20 + 9 * 5 + 2 * 2, prot=10, cho=20, fat=5, fib=2)
    assert errata.atwater_ok(ok)
    assert not errata.atwater_ok(values(kcal=500, prot=10, cho=20, fat=5, fib=2))
    assert errata.atwater_ok(values(kcal=3, prot=0, cho=0, fat=0, fib=0))          # ±5 kcal absolute
    foods = [food("A000001", "gut", kcal=169, prot=10, cho=20, fat=5, fib=2), food("A000002", "falsch", kcal=500, prot=1, cho=1, fat=1, fib=0)]
    share, bad = errata.atwater_share(foods)
    assert share == 0.5 and len(bad) == 1 and "A000002" in bad[0]


# --------------------------------------------------------------------------------------------
# dishes


def dish(ings, yield_g=100.0):
    return curated.Dish(id="eg:test", name="Test", rank=10, grp="Y", aliases=[], terms=[], servings=1, yield_g=yield_g,
                        portion_label="Portion", portion_g=100, recipe_de="x" * 40, ingredients=ings, file="test.toml")


def test_dish_per_100_g_with_cooking_loss():
    bls = {"A000001": values(kcal=100, prot=10, fat=0, cho=0, fib=0), "A000002": values(kcal=900, prot=0, fat=100, cho=0, fib=0)}
    d = dish([("A000001", 180.0, ""), ("A000002", 20.0, "")], yield_g=160.0)
    v = dishes.compute(d, bls, ["NA"])
    assert v.values["ENERCC"] == pytest.approx((180 + 180) * 100 / 160)
    assert v.values["FAT"] == pytest.approx(20 * 100 / 160)
    assert dict(v.components) == {"A000001": pytest.approx(112.5), "A000002": pytest.approx(12.5)}
    assert v.raw_total_g == 200


def test_dish_missing_values_and_plausibility():
    a = values(kcal=100)
    b = values(kcal=100)
    b["FASAT"] = None
    v = dishes.compute(dish([("A000001", 95.0, ""), ("A000002", 5.0, "")]), {"A000001": a, "A000002": b}, [])
    assert v.values["FASAT"] is not None                     # 5 % unknown: still computed
    v = dishes.compute(dish([("A000001", 80.0, ""), ("A000002", 20.0, "")]), {"A000001": a, "A000002": b}, [])
    assert v.values["FASAT"] is None                         # 20 % unknown: NULL
    with pytest.raises(dishes.DishError):
        dishes.compute(dish([("A000001", 100.0, "")], yield_g=5), {"A000001": a}, [])
    with pytest.raises(dishes.DishError, match="fehlt"):
        dishes.compute(dish([("Z999999", 100.0, "")]), {}, [])


# --------------------------------------------------------------------------------------------
# curated layer (real files)


CUR = curated.load(CURATED)


def test_curated_files_pass_the_lint():
    assert CUR.problems == []
    assert len(CUR.display_names) >= 300 and len(CUR.dishes) >= 20 and len(CUR.synonym_groups()) >= 100
    assert len(CUR.portions) >= 300 and len(CUR.term_boost) >= 100


def search_words() -> str:
    parts = [r["name"] + " " + r["terms"] for r in CUR.display_names] + [r["alias"] for r in CUR.aliases]
    parts += [r["term"] for r in CUR.synonyms] + [d.name + " " + " ".join(d.aliases) for d in CUR.dishes]
    return " " + searchtext.norm(" ".join(parts)) + " "


@pytest.mark.parametrize("term", [
    "Paradeiser", "Erdäpfel", "Topfen", "Schlagobers", "Obers", "Sauerrahm", "Faschiertes", "Marillen", "Karfiol", "Kren",
    "Fisolen", "Ribisel", "Semmel", "Kipferl", "Powidl", "Germ", "Kohlsprossen", "Melanzani", "Eierschwammerl", "Kukuruz",
    "Vogerlsalat", "Häuptelsalat", "Rote Rüben", "Weichseln", "Zwetschken", "Stelze", "Beiried", "Lungenbraten", "Hendl",
    "Wiener Schnitzel", "Kaiserschmarrn", "Rindsgulasch", "Tafelspitz", "Germknödel", "Leberkäse", "Käsekrainer", "Liptauer",
    "Erdäpfelsalat", "Topfenstrudel", "Palatschinken", "Melange", "Verlängerter", "Krügerl", "Spritzer",
])
def test_austrian_terms_are_curated(term):
    assert f" {searchtext.norm(term)} " in search_words()


def test_short_aliases():
    alias = {(r["id"], searchtext.norm(r["alias"])) for r in CUR.aliases}
    assert ("E111100", "ei") in alias and ("E111100", "eier") in alias
    assert any(a == "ol" for _, a in alias)
    heads = searchtext.load_heads(HEADS)
    assert "ol" in heads and "ei" not in heads          # „…frei“ must not become „ei“
    assert "ei" not in searchtext.compose(["Joghurt laktosefrei"], heads).split()


def test_synonym_groups_avoid_too_broad_terms():
    terms = {t for g in CUR.synonym_groups().values() for t in g}
    assert "huhn" not in terms and "filet" not in terms
    assert all(len(t) >= 3 for t in terms)


def test_lint_reports_broken_rows(tmp_path):
    for f in CURATED.glob("*.csv"):
        (tmp_path / f.name).write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "dishes").mkdir()
    with (tmp_path / "portions.csv").open("a", encoding="utf-8") as fh:
        fh.write("B511000,Stück,Stück (55 g),60,1,xx\n")
    with (tmp_path / "synonyms.csv").open("a", encoding="utf-8") as fh:
        fh.write("999,ei,AT\n")
    (tmp_path / "dishes" / "kaputt.toml").write_text('id = "eg:anders"\nname = "X"\nrank = 500\n', encoding="utf-8")
    probs = "\n".join(curated.load(tmp_path).problems)
    for needle in ("key nur", "muss mit der Menge enden", "Standardportionen", "Quelle", "unter 3 Zeichen", "lückenlos", "Schlüssel fehlen"):
        assert needle in probs, needle


def test_label_quantity_rule():
    assert curated.label_qty_ok("Krügerl (0,5 l)", 500)
    assert curated.label_qty_ok("Stück, mittel (125 g)", 125)
    assert not curated.label_qty_ok("Stück (125 g)", 120)
    assert not curated.label_qty_ok("Stück", 120)


def test_liquid_rules_keep_powders_in_grams():
    rules = CUR.liquids
    assert bb.liquid_density("P161000", "Lagerbier hell", rules) == pytest.approx(1.01)
    assert bb.liquid_density("M111300", "Vollmilch frisch, 3,5 % Fett, pasteurisiert", rules) == pytest.approx(1.03)
    assert bb.liquid_density("N410100", "Kaffee (Getränk)", rules) == pytest.approx(1.0)
    assert bb.liquid_density("N420100", "Kaffee (Getränk) aus Instantpulver", rules) == pytest.approx(1.0)
    assert bb.liquid_density("N420900", "Instantkaffeepulver", rules) is None
    assert bb.liquid_density("Q180000", "Rapsöl/Rüböl", rules) is None
    assert bb.liquid_density("M141300", "Joghurt mild, mind. 3,5 % Fett", rules) is None


# --------------------------------------------------------------------------------------------
# golden set


def test_golden_file_format_and_split():
    rows, problems, freeze = golden.parse(GOLDEN)
    assert problems == [] and freeze == "2026-12-20"
    assert len(rows) >= 200
    splits = {s: sum(r.split == s for r in rows) for s in golden.SPLITS}
    assert min(splits.values()) >= 0.4 * len(rows)
    dish_ids = {d.id for d in CUR.dishes}
    for r in rows:
        for e in r.expected:
            if e.startswith("basis:eg:"):
                assert e[len("basis:"):] in dish_ids, (r.qid, e)


def test_golden_contains_the_plan_queries():
    queries = {r.query for r in golden.parse(GOLDEN)[0]}
    for q in ["paradeiser", "topfen", "erdäpfel", "semmel", "kaisersemmel", "käse", "kaese", "bergkäse", "brot", "vollkornbrot",
              "joghurt", "milch", "obers", "faschiertes", "karfiol", "marillen", "melange", "verlängerter", "leberkässemmel",
              "extrawurst", "extrawurstsemmel", "krapfen", "almdudler", "kaiserschmarrn", "kasnudeln", "jause", "brettljause",
              "schnitzel", "wiener schnitzel", "backhendl", "gulasch", "spritzer", "radler", "krügerl bier", "ei", "eier", "öl", "tee"]:
        assert q in queries, q


def test_golden_is_readable_by_gate_6():
    import gates  # noqa: PLC0415  (food-data/pipeline/gates.py, B2)

    items = gates.parse_golden(GOLDEN)
    assert len(items) == len(golden.parse(GOLDEN)[0])
    assert all(it["ids"] and all(pk in ("basis", "off_at") for pk, _ in it["ids"]) for it in items)


# --------------------------------------------------------------------------------------------
# search_text


def test_search_text_composition():
    heads = ["ei", "ol"]
    assert searchtext.compose(["Rote Rüben", "Rote Rübe/Rote Bete, roh", "Rote Bete"], heads) == "rote ruben rote rube rote bete roh"
    assert searchtext.compose(["Rapsöl", "Rapsöl/Rüböl"], heads) == "rapsol rapsol rubol ol"
    assert searchtext.compose(["Ei roh", "Hühnerei roh", "Eier"], heads) == "ei roh huhnerei roh eier"
    t = searchtext.compose(["Spiegelei"], heads)
    assert searchtext.matches_query(t, searchtext.query_variants("ei"))
    assert not searchtext.matches_query("freiland", searchtext.query_variants("ei"))


# --------------------------------------------------------------------------------------------
# pack writer: synthetic foods for every curated code, real curated layer, frozen DDL


def synthetic_foods() -> list[bls_reader.BlsFood]:
    codes = {r["id"] for r in CUR.display_names}
    codes |= {r["id"] for r in CUR.aliases + CUR.portions if curated.BLS_CODE_RE.match(r["id"])}
    codes |= {c for d in CUR.dishes for c, _, _ in d.ingredients}
    codes |= {"G760200", "P161000", "N420900"}
    names = {"G760200": "Erbse grün, tiefgefroren", "P161000": "Lagerbier hell", "N420900": "Instantkaffeepulver"}
    return [food(c, names.get(c, f"Lebensmittel {c} roh"), kcal=100 + i % 50) for i, c in enumerate(sorted(codes))]


@pytest.fixture(scope="module")
def pack(tmp_path_factory):
    heads = searchtext.load_heads(HEADS)
    data = bb.assemble(synthetic_foods(), CUR, heads)
    meta = {"schema_version": "1.0", "pack_id": "basis", "data_version": "1.0.0", "built_at": "2026-12-20T00:00:00Z",
            "licence": "CC-BY-4.0", "licence_url": bb.LICENCE_URL, "attribution_de": bb.ATTRIBUTION_DE, "source": "BLS 4.0",
            "rows": str(len(data.foods)), "search_rule": "substr-v1", "pack_kind": "release"}
    d = tmp_path_factory.mktemp("pack")
    a, b = d / "a" / "basis-1.0.0.sqlite", d / "b" / "basis-1.0.0.sqlite"
    for p in (a, b):
        p.parent.mkdir()
        bb.write_pack(p, bb.assemble(synthetic_foods(), CUR, heads), meta)
    return a, b, data


def objects(con: sqlite3.Connection) -> set:
    return {(t, n, tb, re.sub(r"\s+", " ", s or "").strip()) for t, n, tb, s in con.execute("SELECT type, name, tbl_name, sql FROM sqlite_master")}


def test_pack_matches_the_frozen_ddl_exactly(pack):
    a, _, _ = pack
    ref = sqlite3.connect(":memory:")
    ref.executescript((FOOD_DATA / "schema" / "basis.sql").read_text(encoding="utf-8"))
    con = sqlite3.connect(a)
    assert objects(con) == objects(ref)
    assert con.execute("PRAGMA page_size").fetchone()[0] == 4096
    assert con.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_pack_is_deterministic(pack):
    a, b, _ = pack
    assert a.read_bytes() == b.read_bytes()


def test_pack_meta_and_sources(pack):
    a, _, _ = pack
    con = sqlite3.connect(a)
    contract = json.loads((FOOD_DATA / "schema" / "contract.json").read_text(encoding="utf-8"))
    req = contract.get("required_meta_keys") or contract.get("REQUIRED_META_KEYS") or []
    meta = dict(con.execute("SELECT key, value FROM meta"))
    assert all(k in meta for k in req)
    assert meta["licence"] == "CC-BY-4.0" and "Max Rubner-Institut" in meta["attribution_de"]
    src = {r[0]: r for r in con.execute("SELECT id, licence, attribution_de FROM source")}
    assert set(src) == {"bls", "eg"} and src["bls"][1] == "CC-BY-4.0"


def test_pack_rows(pack):
    a, _, data = pack
    con = sqlite3.connect(a)
    ids = [r[0] for r in con.execute("SELECT id FROM food ORDER BY rowid")]
    assert ids[-len(CUR.dishes):] == sorted(d.id for d in CUR.dishes)        # dishes last
    r = dict(zip(["name", "basis", "density", "rank", "search_text"],
                 con.execute("SELECT name, basis, density, rank, search_text FROM food WHERE id = 'P161000'").fetchone()))
    assert r["basis"] == 1 and r["density"] == pytest.approx(1.01) and r["rank"] > 0 and "krugerl" in r["search_text"]
    assert con.execute("SELECT basis FROM food WHERE id = 'N420900'").fetchone()[0] == 0
    assert ("G760200", "TK", "tk", "ALL") in con.execute("SELECT food_id, alias, alias_norm, region FROM alias").fetchall()
    for (sj,) in con.execute("SELECT micro_json FROM food WHERE micro_json IS NOT NULL LIMIT 50"):
        assert set(json.loads(sj)) <= set(bls_reader.MICRO)
    assert "\n" not in "".join(t for (t,) in con.execute("SELECT search_text FROM food"))
    assert con.execute("SELECT count(*) FROM portion WHERE food_id LIKE 'eg:%'").fetchone()[0] >= len(CUR.dishes)
    for label, qty in con.execute("SELECT label, qty FROM portion"):
        assert curated.label_qty_ok(label, qty), label


def test_pack_search_finds_austrian_words(pack):
    a, _, _ = pack
    ids, texts, prior, groups = bb.pack_search_rows(a)
    syn = searchtext.build_synonym_index(list(groups.values()))
    for q, want in [("paradeiser", "G561100"), ("tomaten", "G561100"), ("erdäpfel", "K110132"), ("semmel", "B511000"),
                    ("topfen", "M713100"), ("ei", "E111100"), ("öl", "Q180000"), ("tk", "G760200"), ("leberkässemmel", "eg:leberkaessemmel")]:
        top = [ids[i] for i in bb.search(texts, prior, syn, q)]
        assert want in top, q
