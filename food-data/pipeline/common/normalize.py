"""Text normalisation shared with the app (PLAN 5.6 „Text", PLAN 5.14 step 3).

`norm`, `STOP_WORDS`, `query_tokens` and `stem` mirror `src/lib/nutrition/norm.ts` of the app
exactly; `food-data/shared/test-vectors.json` (`norm`) is the contract both sides test.

    1. lower case · 2. NFD, combining marks removed (ä → a) · 3. ß → ss ·
    4. ae/oe/ue → a/o/u (index and query alike, „Käse"/„Kaese" meet) ·
    5. every character outside [a-z0-9] → space, runs collapsed, trimmed.

The display helpers below (`clean_text`, `tidy_name`, `first_brand`) are pipeline-only (PLAN 5.5
per-row rules): they shape the names the app shows, never the search rule.
"""
from __future__ import annotations

import html
import re
import unicodedata

STOP_WORDS = frozenset({"mit", "und", "von", "der", "die", "das", "aus"})

_COMBINING = re.compile("[\u0300-\u036f]")
_NON_ALNUM = re.compile("[^a-z0-9]+")


def norm(text: str | None) -> str:
    """norm() of the app (norm.ts); `None` gives ''."""
    if not text:
        return ""
    s = unicodedata.normalize("NFD", text.lower())
    s = _COMBINING.sub("", s).replace("ß", "ss").replace("ae", "a").replace("oe", "o").replace("ue", "u")
    return _NON_ALNUM.sub(" ", s).strip()


def query_tokens(text: str | None) -> list[str]:
    """Normalised query tokens without stop words (queryTokens in norm.ts)."""
    n = norm(text)
    return [] if n == "" else [t for t in n.split(" ") if t not in STOP_WORDS]


def stem(token: str) -> str:
    """Strip -en/-n/-e/-s when the token is longer than 5 characters (stem in norm.ts)."""
    if len(token) <= 5:
        return token
    for suffix in ("en", "n", "e", "s"):
        if token.endswith(suffix):
            return token[: -len(suffix)]
    return token


# --------------------------------------------------------------------------------------------
# display text (pipeline only)

#: zero-width and invisible format characters, soft hyphen, BOM
_INVISIBLE = re.compile("[\u00ad\u180e\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")
_CONTROL = re.compile("[\u0000-\u001f\u007f-\u009f]")
_SPACES = re.compile(r"\s+")
_UNITS = {"G", "KG", "MG", "ML", "CL", "DL", "L"}


def clean_text(text: str | None, limit: int | None = None) -> str | None:
    """Strips invisible characters, decodes HTML entities, collapses whitespace; '' → None.
    With `limit`, cuts at a word boundary (≤ limit characters)."""
    if text is None:
        return None
    s = str(text)
    if "&" in s and ";" in s:
        s = html.unescape(s)
    s = _INVISIBLE.sub("", s)
    s = _CONTROL.sub(" ", s)
    s = _SPACES.sub(" ", s).strip()
    if not s:
        return None
    if limit is not None and len(s) > limit:
        cut = s[:limit]
        if " " in cut[limit // 2 :]:
            cut = cut[: cut.rfind(" ")]
        s = cut.rstrip(" ,;:-–/(")
    return s or None


def _is_shouting(s: str) -> bool:
    letters = [c for c in s if c.isalpha()]
    if len(letters) < 4:
        return False
    upper = sum(1 for c in letters if c.isupper())
    return upper / len(letters) > 0.70


def _title_word(word: str, keep: set[str]) -> str:
    letters = [c for c in word if c.isalpha()]
    if not letters:
        return word
    if word.upper() in _UNITS:
        return word.lower() if word.upper() != "L" else "l"
    if len(letters) <= 3 or norm(word) in keep:
        return word  # short tokens and brand tokens stay as written (NÖM, BIO, UHT, XXL)
    parts = re.split(r"([-/])", word)
    out = []
    for p in parts:
        if p and p[0].isalpha():
            out.append(p[0].upper() + p[1:].lower())
        else:
            out.append(p.lower() if p.isalpha() else p)
    return "".join(out)


def tidy_name(name: str | None, brand: str | None = None, limit: int = 120) -> str | None:
    """Display name (PLAN 5.5): cleaned, shouting names (> 70 % upper-case letters) title-cased
    while short tokens and the brand's own tokens are kept, at most `limit` characters."""
    s = clean_text(name)
    if s is None:
        return None
    if _is_shouting(s):
        keep = set(norm(brand).split()) if brand else set()
        keep = {k for k in keep if len(k) <= 4}
        s = " ".join(_title_word(w, keep) for w in s.split(" "))
    return clean_text(s, limit)


def first_brand(brands: str | None, limit: int = 60) -> str | None:
    """First entry of the comma-separated `brands` field (PLAN 5.5)."""
    if not brands:
        return None
    for part in str(brands).split(","):
        b = clean_text(part, limit)
        if b and norm(b):
            return b
    return None
