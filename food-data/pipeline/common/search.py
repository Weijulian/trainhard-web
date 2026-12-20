"""Search rule `substr-v1` (PLAN-WEB 4.4) and the packs' `search_text`.

The rule mirrors the app's `src/lib/nutrition/substr.ts` (and the spike reference
`scripts/food-smoke/py/substr.py` it was started from); parity through
`food-data/shared/search-vectors.json` (pytest) – the app runs the same file in Jest:

    A row is a candidate when EVERY query token matches with at least one of its variants (the
    token, its stem, the synonyms of both) as a substring of the row's `search_text`. Variants
    shorter than 3 characters must match a whole word („ei" finds „ei", not „freiland").

Candidates of one pack are at most 300 rows, ordered by the pack's prior (OFF `pop`, basis
`rank`; ties by id) – gates 5 and 6 use exactly that (`candidates`).

`search_text` of an OFF product (PLAN-WEB 4.4) = norm(name) ‖ norm(brand) ‖ compound heads of the
name (`shared/heads.txt`): every word that ends in a head and is longer than it adds the head
(the app's fixture builder `headsOf` does the same). Two size savings keep the candidate set
identical: a brand whose words already stand in the name is not repeated, and a head that is
already a whole word of the text is not added again.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable, Sequence

from .normalize import norm, query_tokens, stem

RULE = "substr-v1"
SUBSTR_MIN_LEN = 3
CANDIDATE_LIMIT = 300

SynonymIndex = dict[str, list[str]]


def build_synonym_index(groups: Iterable[Sequence[str]]) -> SynonymIndex:
    index: SynonymIndex = {}
    for group in groups:
        for term in group:
            lst = index.setdefault(term, [])
            for other in group:
                if other not in lst:
                    lst.append(other)
    return index


def token_variants(token: str, synonyms: SynonymIndex | None = None) -> list[str]:
    out: list[str] = []

    def add(v: str) -> None:
        if v != "" and v not in out:
            out.append(v)

    add(token)
    add(stem(token))
    if synonyms:
        for base in list(out):
            for s in synonyms.get(base, []):
                add(s)
    return out


def query_variants(query: str, synonyms: SynonymIndex | None = None) -> list[list[str]]:
    return [token_variants(t, synonyms) for t in query_tokens(query)]


def variant_matches(search_text: str, variant: str) -> bool:
    if len(variant) >= SUBSTR_MIN_LEN:
        return variant in search_text
    return f" {variant} " in f" {search_text} "


def matches_query(search_text: str, variants: Sequence[Sequence[str]]) -> bool:
    if not variants:
        return False
    return all(any(variant_matches(search_text, v) for v in vs) for vs in variants)


def candidates(rows: Iterable[tuple[int, str, int]], variants: Sequence[Sequence[str]], limit: int = CANDIDATE_LIMIT) -> list[int]:
    """Ids of the matching rows `(id, search_text, prior)`, at most `limit`, highest prior first
    (ties: smaller id first) – the per-pack candidate list of PLAN-WEB 4.4."""
    if not variants:
        return []
    hits = [(-prior, rid) for rid, text, prior in rows if matches_query(text, variants)]
    hits.sort()
    return [rid for _, rid in hits[:limit]]


# --------------------------------------------------------------------------------------------
# search_text


def load_heads(path: Path) -> list[str]:
    """Compound heads from `shared/heads.txt` (curated, D3): one head per line, `#` starts a
    comment, the first word of a line counts; normalised, order kept, duplicates dropped.
    A missing file gives [] (the caller logs it)."""
    if not path.is_file():
        return []
    out: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        h = norm(line.split()[0].split("\t")[0])
        if h and " " not in h and h not in out:
            out.append(h)
    return out


def heads_of(norm_text: str, heads: Sequence[str]) -> list[str]:
    """Heads of the compound words of an already normalised text (headsOf of the app's fixtures)."""
    out: list[str] = []
    for w in norm_text.split(" "):
        for h in heads:
            if len(w) > len(h) and w.endswith(h) and h not in out:
                out.append(h)
    return out


def product_search_text(name: str, brand: str | None, heads: Sequence[str]) -> str:
    """`product.search_text` of the off_at pack (see the module docstring)."""
    n = norm(name)
    b = norm(brand) if brand else ""
    parts = [n]
    if b and f" {b} " not in f" {n} ":
        parts.append(b)
    words = set(" ".join(parts).split(" "))
    parts += [h for h in heads_of(n, heads) if h not in words]
    return " ".join(p for p in parts if p)
