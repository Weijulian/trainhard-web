"""Barcode normalisation and classification (PLAN 6.1), mirror of the app's
`src/lib/nutrition/gtin.ts`; contract vectors `gtin` and `gtinCandidates` in
`food-data/shared/test-vectors.json`.

Canonical form: GTIN-14 as text ('0' padded); the catalogue key is the same number as INTEGER.
Classes: `normal` (every EAN-8, including the `0…`/`2…` own-brand codes of discounters),
`restricted13` (EAN-13 prefix 20–29 and 02x/04x: kept, looked up like `normal`), `not_food`
(ISSN/ISBN 977–979, coupons 98x/99x), `invalid`.

`off_code_key` is the pipeline rule for the codes Open Food Facts stores (PLAN 5.5 per-row rules
plus the UPC-E finding of probe P2), see its docstring.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_DIGITS = re.compile(r"\D")


@dataclass(frozen=True)
class Gtin:
    gtin14: str
    key: int
    cls: str  # 'normal' | 'restricted13' | 'not_food' | 'invalid'
    from_upc_e: bool


def gs1_check_digit(body: str) -> int:
    """GS1 mod-10 check digit of `body` (all digits except the check digit)."""
    total = 0
    for i, ch in enumerate(reversed(body)):
        d = ord(ch) - 48
        total += d * 3 if i % 2 == 0 else d
    return (10 - total % 10) % 10


def has_valid_check_digit(code: str) -> bool:
    if not re.fullmatch(r"\d{2,}", code or ""):
        return False
    return gs1_check_digit(code[:-1]) == ord(code[-1]) - 48


def expand_upc_e(code: str) -> str | None:
    """UPC-E (8 digits, number system 0/1) → UPC-A (12 digits), or None (not UPC-E / bad check)."""
    if not re.fullmatch(r"[01]\d{7}", code or ""):
        return None
    ns, d, check = code[0], code[1:7], code[7]
    last = d[5]
    if last in "012":
        body = f"{ns}{d[0]}{d[1]}{last}0000{d[2]}{d[3]}{d[4]}"
    elif last == "3":
        body = f"{ns}{d[0]}{d[1]}{d[2]}00000{d[3]}{d[4]}"
    elif last == "4":
        body = f"{ns}{d[0]}{d[1]}{d[2]}{d[3]}00000{d[4]}"
    else:
        body = f"{ns}{d[0]}{d[1]}{d[2]}{d[3]}{d[4]}0000{last}"
    upc_a = body + check
    return upc_a if has_valid_check_digit(upc_a) else None


def compress_upc_a(upc_a: str) -> str | None:
    """UPC-A (12 digits) → its 8-digit UPC-E form, or None."""
    if not re.fullmatch(r"[01]\d{11}", upc_a or ""):
        return None
    ns, m, p, check = upc_a[0], upc_a[1:6], upc_a[6:11], upc_a[11]
    data = None
    if re.fullmatch(r"\d\d[012]00", m) and re.fullmatch(r"00\d{3}", p):
        data = f"{m[0]}{m[1]}{p[2]}{p[3]}{p[4]}{m[2]}"
    elif re.fullmatch(r"\d{3}00", m) and re.fullmatch(r"000\d\d", p):
        data = f"{m[0]}{m[1]}{m[2]}{p[3]}{p[4]}3"
    elif re.fullmatch(r"\d{4}0", m) and re.fullmatch(r"0000\d", p):
        data = f"{m[0]}{m[1]}{m[2]}{m[3]}{p[4]}4"
    elif re.fullmatch(r"0000[5-9]", p) and m[4] != "0":
        data = f"{m}{p[4]}"
    if data is None:
        return None
    e = f"{ns}{data}{check}"
    return e if expand_upc_e(e) == upc_a else None


def classify(gtin14: str, was_ean8: bool) -> str:
    if was_ean8 or gtin14.startswith("000000"):
        return "normal"
    if gtin14[0] != "0":
        return "normal"  # real GTIN-14 (cases)
    g13 = gtin14[1:]
    if re.match(r"97[789]", g13) or re.match(r"9[89]", g13):
        return "not_food"
    if g13[0] == "2" or g13.startswith("02") or g13.startswith("04"):
        return "restricted13"
    return "normal"


def normalize_gtin(text: str, fmt: str | None = None) -> Gtin:
    """normalizeGtin of gtin.ts. `fmt` = scanner format ('EAN13' | 'EAN8' | 'UPCA' | 'UPCE')."""
    digits = _DIGITS.sub("", text or "")
    invalid = Gtin(digits.rjust(14, "0")[-14:], 0, "invalid", False)
    if len(digits) == 0 or len(digits) > 14:
        return invalid
    if fmt == "UPCE" and len(digits) == 8:
        upc_a = expand_upc_e(digits)
        if not upc_a:
            return invalid
        g = upc_a.rjust(14, "0")
        return Gtin(g, int(g), classify(g, False), True)
    if len(digits) not in (8, 12, 13, 14) or not has_valid_check_digit(digits):
        return invalid
    g = digits.rjust(14, "0")
    return Gtin(g, int(g), classify(g, len(digits) == 8), fmt == "UPCE")


def _upc_e8_key(code8: str) -> Gtin:
    g = code8.rjust(14, "0")
    return Gtin(g, int(g), "normal", True)


def gtin_candidates(text: str, fmt: str | None = None) -> list[Gtin]:
    """Catalogue keys to try for a code, in order (gtinCandidates of gtin.ts)."""
    digits = _DIGITS.sub("", text or "")
    out: list[Gtin] = []

    def add(g: Gtin | None) -> None:
        if g and g.cls != "invalid" and all(o.gtin14 != g.gtin14 for o in out):
            out.append(g)

    def as_upc_e(code8: str) -> None:
        expanded = normalize_gtin(code8, "UPCE")
        if expanded.cls == "invalid":
            return
        add(expanded)
        add(_upc_e8_key(code8))

    if fmt == "UPCE":
        if len(digits) == 8:
            as_upc_e(digits)
        else:
            g = normalize_gtin(digits, "UPCE")
            add(g)
            e = compress_upc_a(g.gtin14[2:]) if g.cls != "invalid" and g.gtin14.startswith("00") else None
            if e:
                add(_upc_e8_key(e))
    elif fmt is None and len(digits) == 8:
        add(normalize_gtin(digits))
        as_upc_e(digits)
    else:
        add(normalize_gtin(digits, fmt))
    return out


# --------------------------------------------------------------------------------------------
# pipeline rule for Open Food Facts codes


@dataclass(frozen=True)
class OffKey:
    key: int
    gtin14: str
    cls: str
    kind: str  # 'ean8' | 'upce' | 'gtin'


def off_code_key(code: str | None) -> tuple[OffKey | None, str]:
    """Pack key of a code as Open Food Facts stores it → (key, '') or (None, drop reason).

    - 8 digits with a valid EAN-8 check digit → the EAN-8 key (class normal; `0…`/`2…` own-brand
      codes of discounters are kept).
    - 8 digits that are no valid EAN-8 but a valid UPC-E → the **expanded** GTIN (UPC-A). The app
      tries the expanded key first for a scanned UPC-E and for a typed 8-digit code
      (gtinCandidates), so the product stays reachable from every path; and an OFF double entry
      of the same barcode (probe P2: `04963406` and `0049000006346` are two OFF products) becomes
      one key collision that the dedup winner rule decides.
    - 12/13/14 digits with a valid check digit → GTIN-14 key; ISBN/ISSN and coupons are dropped.
    - anything else (bad check digit, 9–11 digits, letters) is dropped.
    """
    digits = code or ""
    if not digits.isdigit():
        return None, "code_not_digits"
    if len(digits) == 8:
        if has_valid_check_digit(digits):
            g = digits.rjust(14, "0")
            return OffKey(int(g), g, "normal", "ean8"), ""
        upc_a = expand_upc_e(digits)
        if upc_a:
            g = upc_a.rjust(14, "0")
            return OffKey(int(g), g, classify(g, False), "upce"), ""
        return None, "code_check_digit"
    if len(digits) not in (12, 13, 14):
        return None, "code_length"
    if not has_valid_check_digit(digits):
        return None, "code_check_digit"
    g = digits.rjust(14, "0")
    cls = classify(g, False)
    if cls == "not_food":
        return None, "code_not_food"
    return OffKey(int(g), g, cls, "gtin"), ""


def restricted_class(gtin14: str) -> str | None:
    """Restricted-prefix class of a pack key for REPORT.md and gate 11 (P1's classes):
    'ean8_0' / 'ean8_2' (8-digit codes starting with 0 / 2), 'ean13_02x', 'ean13_04x',
    'ean13_20_29'; None for other codes."""
    if gtin14.startswith("000000"):
        c8 = gtin14[6:]
        if c8[0] == "0":
            return "ean8_0"
        if c8[0] == "2":
            return "ean8_2"
        return None
    if gtin14[0] != "0":
        return None
    g13 = gtin14[1:]
    if g13.startswith("02"):
        return "ean13_02x"
    if g13.startswith("04"):
        return "ean13_04x"
    if g13[0] == "2":
        return "ean13_20_29"
    return None
