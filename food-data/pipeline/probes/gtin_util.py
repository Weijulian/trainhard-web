"""Small GTIN helpers for the probes only (the pipeline's own gtin() is common/gtin.py, B2)."""
from __future__ import annotations


def gs1_check_digit(body: str) -> int:
    """Check digit for the digits before it (GS1 mod 10, weights 3/1 from the right)."""
    total = 0
    for i, ch in enumerate(reversed(body)):
        total += int(ch) * (3 if i % 2 == 0 else 1)
    return (10 - total % 10) % 10


def gs1_valid(code: str) -> bool:
    return code.isdigit() and len(code) in (8, 12, 13, 14) and gs1_check_digit(code[:-1]) == int(code[-1])


def expand_upce(code: str) -> str | None:
    """UPC-E (8 digits, number system 0/1) -> UPC-A (12 digits); None if not UPC-E shaped."""
    if len(code) != 8 or not code.isdigit() or code[0] not in "01":
        return None
    n, d, c = code[0], code[1:7], code[7]
    d1, d2, d3, d4, d5, d6 = d
    if d6 in "012":
        body = d1 + d2 + d6 + "0000" + d3 + d4 + d5
    elif d6 == "3":
        body = d1 + d2 + d3 + "00000" + d4 + d5
    elif d6 == "4":
        body = d1 + d2 + d3 + d4 + "00000" + d5
    else:
        body = d1 + d2 + d3 + d4 + d5 + "0000" + d6
    return n + body + c
