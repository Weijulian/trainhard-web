"""Search rule substr-v1 (PLAN-WEB 4.4) in common/search.py: parity with the app through the frozen
`shared/search-vectors.json`, candidates ≤ 300 by prior, `search_text` of OFF products. No network."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

FOOD_DATA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FOOD_DATA / "pipeline"))

from common import search as s  # noqa: E402

SV = json.loads((FOOD_DATA / "shared" / "search-vectors.json").read_text(encoding="utf-8"))
SYN = s.build_synonym_index(SV["synonyms"])


def test_vectors_are_rule_substr_v1():
    assert SV["rule"] == s.RULE == "substr-v1"


@pytest.mark.parametrize("case", SV["cases"], ids=lambda c: repr(c["q"]))
def test_search_vector_parity(case):
    vs = s.query_variants(case["q"], SYN)
    got = [r["id"] for r in SV["rows"] if s.matches_query(r["search_text"], vs)]
    assert got == case["ids"]


def test_short_variants_match_whole_words_only():
    assert s.matches_query("s budget eier freiland 10 stk ei", s.query_variants("ei"))
    assert not s.matches_query("freiland eierlikor", s.query_variants("ei"))
    assert s.matches_query("rapsol speiseol ol", s.query_variants("Öl"))


def test_token_variants_order_and_synonyms():
    assert s.token_variants("semmeln") == ["semmeln", "semmel"]
    assert s.token_variants("topfen", SYN) == ["topfen", "topf", "quark"]  # stem of a 6-letter token


def test_candidates_are_capped_and_ordered_by_prior():
    rows = [(i, "milch vollmilch", i % 7) for i in range(1, 1001)]
    got = s.candidates(rows, s.query_variants("milch"))
    assert len(got) == 300
    priors = [i % 7 for i in got]
    assert priors == sorted(priors, reverse=True)
    assert got[:3] == [6, 13, 20]  # ties: smaller id first
    assert s.candidates(rows, s.query_variants("")) == []


def test_heads_file_format(tmp_path):
    p = tmp_path / "heads.txt"
    p.write_text("# Wortköpfe\nmilch\nKäse  # Kommentar\nöl\nmilch\n\nbrötchen\tBrötchen\n", encoding="utf-8")
    assert s.load_heads(p) == ["milch", "kase", "ol", "brotchen"]
    assert s.load_heads(tmp_path / "fehlt.txt") == []


def test_product_search_text_name_brand_heads():
    heads = ["milch", "ol", "brot", "eier"]
    assert s.product_search_text("Bio Vollmilch 3,5%", "Ja! Natürlich", heads) == "bio vollmilch 3 5 ja naturlich milch"
    assert s.product_search_text("Kürbiskernöl steirisch", None, heads) == "kurbiskernol steirisch ol"
    # brand already in the name and a head already a whole word are not repeated
    assert s.product_search_text("Clever Vollkorn Toastbrot", "Clever", heads) == "clever vollkorn toastbrot brot"
    assert s.product_search_text("Milch Vollmilch", None, heads) == "milch vollmilch"


def test_size_savings_keep_the_candidate_set():
    """Skipping a repeated brand or head never changes which queries match (rule substr-v1)."""
    heads = ["milch", "ol", "brot"]
    name, brand = "Clever Milch Vollmilch Kernöl", "Clever"
    full = " ".join([s.norm(name), s.norm(brand)] + s.heads_of(s.norm(name), heads))
    lean = s.product_search_text(name, brand, heads)
    for q in ["clever", "milch", "ol", "Öl", "kern", "vollmilch clever", "ev", "lc", "milc", "brot", "cl"]:
        vs = s.query_variants(q)
        assert s.matches_query(full, vs) == s.matches_query(lean, vs), q
