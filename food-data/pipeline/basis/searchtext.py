"""`food.search_text` of the basis pack (PLAN-WEB 4.4, rule substr-v1).

search_text = norm(name) ‖ norm(BLS name) ‖ norm(aliases) ‖ norm(extra terms) ‖ compound heads,
separated by single spaces. A phrase that already stands in the text as whole words is not repeated
(phrases, not words, are deduplicated: „rote rube rote bete“ must keep „rote bete“ as a substring).
Heads come from `shared/heads.txt`: every word that ends in a head and is longer than it adds the
head as a word of its own („huhnerei“ → „ei“, „rapsol“ → „ol“), so short query tokens that must
match a whole word („ei“, „ol“) find compounds; a head that already is a word is not repeated.

The rule itself (norm, query tokens, stem, variants, matching, candidates) and the heads list are the
pipeline's shared modules `common.normalize` / `common.search` (contract: the app's
`src/lib/nutrition/{norm,substr}.ts`), so the basis pack, the OFF pack and the gates use one
implementation; pytest checks them against `shared/test-vectors.json` and `shared/search-vectors.json`.
"""
from __future__ import annotations

from common.normalize import norm, query_tokens, stem  # noqa: F401  (re-exported for the builder)
from common.search import (  # noqa: F401
    CANDIDATE_LIMIT,
    RULE,
    build_synonym_index,
    candidates,
    heads_of,
    load_heads,
    matches_query,
    query_variants,
)

IMPLEMENTATION = f"{RULE} (common.search)"


def compose(parts: list[str], heads: list[str]) -> str:
    """search_text from raw parts (name, BLS name, aliases, terms): normalised, phrases not repeated."""
    text = ""
    for p in parts:
        n = norm(p)
        if not n:
            continue
        if text and f" {n} " in f" {text} ":
            continue
        text = f"{text} {n}" if text else n
    words = set(text.split(" "))
    extra = [h for h in heads_of(text, heads) if h not in words]
    return " ".join([text] + extra) if extra else text
