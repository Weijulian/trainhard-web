"""Shared building blocks of the OFF build (B2): norm/gtin contract vectors, the OFF code rule,
the Parquet nutrient reader and the quality rules (PLAN 5.5, 5.6, gate 10). No network."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

FOOD_DATA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FOOD_DATA / "pipeline"))
sys.path.insert(0, str(FOOD_DATA / "pipeline" / "off"))

from common import gtin as g  # noqa: E402
from common.normalize import clean_text, first_brand, norm, query_tokens, stem, tidy_name  # noqa: E402
from common.nutrients import (  # noqa: E402
    BIT_ATWATER,
    BIT_FROM_KJ,
    BIT_KJ_AS_KCAL,
    BIT_PREPARED,
    BIT_SERVING,
    read_nutrients,
)
from common.quality import check, quality_score  # noqa: E402

VECTORS = json.loads((FOOD_DATA / "shared" / "test-vectors.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------------ contract vectors (gate 10)


@pytest.mark.parametrize("case", VECTORS["norm"], ids=lambda c: repr(c["in"]))
def test_norm_vectors(case):
    assert norm(case["in"]) == case["out"]


@pytest.mark.parametrize("case", VECTORS["gtin"], ids=lambda c: repr(c["in"]) + str(c.get("format", "")))
def test_gtin_vectors(case):
    r = g.normalize_gtin(case["in"], case.get("format"))
    assert r.cls == case["cls"]
    if "gtin14" in case:
        assert r.gtin14 == case["gtin14"]
        assert r.key == int(case["gtin14"])


@pytest.mark.parametrize("case", VECTORS["gtinCandidates"], ids=lambda c: repr(c["in"]) + str(c.get("format", "")))
def test_gtin_candidate_vectors(case):
    assert [x.gtin14 for x in g.gtin_candidates(case["in"], case.get("format"))] == case["out"]


def test_query_tokens_and_stem():
    assert query_tokens("Brot mit Butter") == ["brot", "butter"]
    assert stem("semmeln") == "semmel"
    assert stem("eier") == "eier"  # ≤ 5 characters stay


# ------------------------------------------------------------------ OFF code rule


def test_off_code_key_keeps_restricted_prefix_codes():
    k, why = g.off_code_key("20917920")  # Lidl 8-digit own brand (P2)
    assert why == "" and k.key == 20917920 and k.cls == "normal" and k.kind == "ean8"
    assert g.restricted_class(k.gtin14) == "ean8_2"
    k, _ = g.off_code_key("2001234567893")
    assert k.cls == "restricted13" and g.restricted_class(k.gtin14) == "ean13_20_29"
    k, _ = g.off_code_key("0212345678909")
    assert g.restricted_class(k.gtin14) == "ean13_02x"
    k, _ = g.off_code_key("07123450")
    assert g.restricted_class(k.gtin14) == "ean8_0"


def test_off_code_key_upce_goes_to_the_expanded_gtin():
    # P2: 04963406 (8-digit UPC-E, no valid EAN-8) and 0049000006346 are two OFF products
    k8, _ = g.off_code_key("04963406")
    k13, _ = g.off_code_key("0049000006346")
    k12, _ = g.off_code_key("049000006346")
    assert k8.kind == "upce" and k8.key == k13.key == k12.key == 49000006346
    # the app finds it for a scanned UPC-E and a typed 8-digit code
    assert k8.gtin14 in [c.gtin14 for c in g.gtin_candidates("04963406", "UPCE")]
    assert k8.gtin14 in [c.gtin14 for c in g.gtin_candidates("04963406")]


def test_off_code_key_valid_ean8_that_is_also_upce_stays_ean8():
    k, _ = g.off_code_key("01234565")  # valid EAN-8 and valid UPC-E (contract vector)
    assert k.kind == "ean8" and k.gtin14 == "00000001234565"


@pytest.mark.parametrize(
    "code,why",
    [("4006381333932", "code_check_digit"), ("9783161484100", "code_not_food"), ("9912345678909", "code_not_food"),
     ("12345678901", "code_length"), ("12a45678", "code_not_digits"), ("", "code_not_digits")],
)
def test_off_code_key_drops(code, why):
    assert g.off_code_key(code) == (None, why)


def test_gtin14_collapse_of_13_and_14_digit_forms():
    a, _ = g.off_code_key("4006381333931")
    b, _ = g.off_code_key("04006381333931")
    assert a.key == b.key


# ------------------------------------------------------------------ display text


def test_tidy_name_title_cases_shouting_names_but_keeps_short_and_brand_tokens():
    assert tidy_name("NÖM VOLLMILCH 3,5% 1 L", "NÖM") == "NÖM Vollmilch 3,5% 1 l"
    assert tidy_name("S-BUDGET EIER FREILAND", "S-Budget") == "S-Budget Eier Freiland"
    assert tidy_name("Manner Neapolitaner Schnitten") == "Manner Neapolitaner Schnitten"


def test_clean_text_strips_invisible_and_limits():
    assert clean_text("Bio\u200b Joghurt\u00ad  natur ") == "Bio Joghurt natur"
    assert clean_text("A &amp; B") == "A & B"
    assert clean_text("   ") is None
    long = "Wort " * 40
    out = clean_text(long, 120)
    assert len(out) <= 120 and not out.endswith(" ")


def test_first_brand():
    assert first_brand("Spar,Spar Natur*pur") == "Spar"
    assert first_brand(" , Ja! Natürlich") == "Ja! Natürlich"
    assert first_brand(None) is None


# ------------------------------------------------------------------ nutrient reader A


def s(**kw):
    base = {"name": None, "value": None, "100g": None, "serving": None, "unit": None, "prepared_value": None,
            "prepared_100g": None, "prepared_serving": None, "prepared_unit": None}
    base.update({k.replace("v100", "100g"): v for k, v in kw.items()})
    return base


def nut(**named):
    from common.nutrients import NUTRIENT_COLUMNS

    return {name: named.get(name.replace("-", "_")) for name in NUTRIENT_COLUMNS}


def test_reader_legacy_values_are_already_normalised():
    # schema < 1003: `100g` is normalised (g), `unit` is only the typed unit
    n = read_nutrients(nut(energy_kcal=s(v100=539.0, unit="kcal"), fat=s(v100=30.9, unit="g"), carbohydrates=s(v100=57.5, unit="g"),
                           proteins=s(v100=6.3, unit="g"), sodium=s(v100=0.4, unit="mg")), 1002, None)
    assert n.kcal == 539.0 and n.flags == 0 and n.kcal_direct
    assert n.salt == pytest.approx(1.0)  # sodium × 2.5, no mg conversion for legacy rows


def test_reader_new_schema_converts_units():
    n = read_nutrients(nut(energy_kj=s(v100=2252.0, unit="kJ"), fat=s(v100=30.9, unit="g"), carbohydrates=s(v100=57.5, unit="g"),
                           proteins=s(v100=6.3, unit="g"), salt=s(v100=107.0, unit="mg")), 1004, None)
    assert n.kcal == pytest.approx(2252 / 4.184) and n.flags & BIT_FROM_KJ
    assert n.salt == pytest.approx(0.107)


def test_reader_atwater_when_no_energy():
    n = read_nutrients(nut(fat=s(v100=10.0), carbohydrates=s(v100=20.0), proteins=s(v100=5.0), fiber=s(v100=2.0)), 1002, None)
    assert n.kcal == pytest.approx(4 * 5 + 4 * 20 + 9 * 10 + 2 * 2) and n.flags & BIT_ATWATER and not n.kcal_direct


def test_reader_per_serving_only_and_small_servings():
    st = nut(energy_kcal=s(serving=80.0, unit="kcal"), fat=s(serving=4.6), carbohydrates=s(serving=8.6), proteins=s(serving=0.9))
    n = read_nutrients(st, 1004, 15.0)
    assert n.kcal == pytest.approx(80 * 100 / 15) and n.flags & BIT_SERVING
    assert read_nutrients(st, 1004, 4.0).kcal is None  # servings < 5 g are not scaled


def test_reader_prepared_only():
    n = read_nutrients(nut(energy_kcal=s(prepared_100g=60.0, prepared_unit="kcal"), fat=s(prepared_100g=2.0, prepared_unit="g")), 1004, None)
    assert n.kcal == 60.0 and n.flags & BIT_PREPARED and n.fat == 2.0


def test_reader_corrects_kj_typed_as_kcal():
    n = read_nutrients(nut(energy_kcal=s(v100=1600.0, unit="kcal"), fat=s(v100=15.0), carbohydrates=s(v100=50.0), proteins=s(v100=8.0)), 1002, None)
    # Atwater 367 kcal; 1600 / 367 ≈ 4.36 → kJ typed into the kcal field
    assert n.flags & BIT_KJ_AS_KCAL and n.kcal == pytest.approx(1600 / 4.184)


def test_reader_estimate_like_marks_ingredient_estimates():
    est = read_nutrients(nut(energy_kcal=s(v100=522.6782, unit="kcal"), fat=s(v100=29.13355, unit="g"), carbohydrates=s(v100=57.5, unit="g"),
                             proteins=s(v100=6.52845, unit="g")), 1004, None)
    label = read_nutrients(nut(energy_kcal=s(v100=539.0, unit="kcal"), fat=s(v100=30.9, unit="g"), carbohydrates=s(v100=57.5, unit="g"),
                               proteins=s(v100=6.3, unit="g")), 1004, None)
    assert est.estimate_like and not label.estimate_like


# ------------------------------------------------------------------ quality


def good(**over):
    base = dict(energy_kcal=s(v100=250.0), fat=s(v100=10.0), saturated_fat=s(v100=4.0), carbohydrates=s(v100=30.0),
                sugars=s(v100=10.0), proteins=s(v100=8.0), salt=s(v100=1.0), fiber=s(v100=2.0))
    base.update(over)
    return read_nutrients(nut(**base), 1002, None)


def test_quality_keeps_a_plausible_product_with_full_score():
    n = good()
    keep, why, warn = check(n, [])
    assert keep and not warn
    assert quality_score(n, 0, True, True, 1_700_000_000, 1_700_000_000) == 95


@pytest.mark.parametrize(
    "over,reason",
    [
        (dict(energy_kcal=s(v100=1200.0)), "kcal_range"),
        (dict(fat=s(v100=-1.0)), "macro_range"),
        (dict(fat=s(v100=60.0), carbohydrates=s(v100=50.0)), "sum_over_105"),
        (dict(saturated_fat=s(v100=11.0)), "sat_fat_gt_fat"),
        (dict(sugars=s(v100=31.0)), "sugars_gt_carbs"),
        (dict(energy_kcal=s(v100=40.0)), "atwater"),
    ],
)
def test_quality_drops(over, reason):
    keep, why, _ = check(good(**over), [])
    assert not keep and why == reason


def test_quality_off_error_tags_drop_and_warn():
    tag = "en:nutrition-packaging-as-sold-100g-saturated-fat-greater-than-fat"
    assert check(good(), [tag])[:2] == (False, "off_error_tag")
    warn_tag = "en:nutrition-packaging-as-sold-100g-energy-value-in-kcal-does-not-match-value-in-kj"
    assert check(good(), [warn_tag]) == (True, "", True)


def test_quality_warns_on_atwater_25_to_50_percent():
    keep, _, warn = check(good(energy_kcal=s(v100=180.0)), [])  # Atwater 266, deviation 32 %
    assert keep and warn
