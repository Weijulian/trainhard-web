"""Plausibility rules, warning flag and quality score q (PLAN 5.6 „Quality").

Drop (reason code): kcal > 950 per 100 g/ml · any macro < 0 or > 100 · fat + carbs + protein +
fibre + salt > 105 · saturated fat > fat + 0.5 · sugars > carbs + 0.5 · |kcal − Atwater| /
max(kcal, Atwater, 20) > 0.5 when Atwater ≥ 5 · Open Food Facts' own nutrition error tags for the
value set in use (`DROP_TAGS`, names verified in probe P1's top-30 list).
Keep with warning (bit4): Atwater deviation 25–50 % or a kJ/kcal mismatch (own check, or OFF's tag
„energy value in kcal does not match value in kJ").

q (0–100) = 30·kcal_direct + 10·(protein, carbs, fat each) + 4·(sugars, sat_fat, salt each) +
3·fibre + 7·(Atwater deviation ≤ 15 %) + 5·(package or serving quantity) + 5·(German name) +
3·(modified ≤ 3 years before the source snapshot) − 15·bit4 − 10·bit2 − 5·bit3, clamped.
„Modified ≤ 3 years" is measured against the snapshot's newest change, not the wall clock, so the
same input always gives the same pack.
"""
from __future__ import annotations

from .nutrients import BIT_PREPARED, BIT_SERVING, BIT_WARNING, KJ_PER_KCAL, Nutrients

#: OFF data-quality error tags (P1) that make the nutrients of the matching value set unusable.
DROP_TAGS = (
    "-value-over-105",
    "-value-total-over-105",
    "saturated-fat-greater-than-fat",
    "sugars-greater-than-carbohydrates",
    "energy-value-in-kcal-greater-than-in-kj",
    "energy-value-in-kcal-and-kj-are-reversed",
)
#: OFF tags that only lower the quality (bit4).
WARN_TAGS = ("energy-value-in-kcal-does-not-match-value-in-kj",)

THREE_YEARS_S = 3 * 365 * 86400


def _tag_applies(tag: str, source: str | None) -> bool:
    """A nutrition error tag concerns the value set we use (as sold / prepared)."""
    if source is None:
        return False
    if source.startswith("prepared"):
        return "-prepared-" in tag
    return "-as-sold-" in tag or ("-prepared-" not in tag)


def atwater_deviation(n: Nutrients) -> float | None:
    if n.atwater is None or n.kcal is None or n.flags & (1 << 1):
        return None
    return abs(n.kcal - n.atwater) / max(n.kcal, n.atwater, 20.0)


def check(n: Nutrients, dq_tags: list[str] | None) -> tuple[bool, str, bool]:
    """(keep, drop reason, warning) for nutrients that have energy."""
    tags = [t for t in (dq_tags or []) if isinstance(t, str)]
    if n.kcal is None:
        return False, "no_energy", False
    if n.kcal < 0 or n.kcal > 950:
        return False, "kcal_range", False
    macros = [n.fat, n.sat_fat, n.carbs, n.sugars, n.fiber, n.protein, n.salt]
    if any(m is not None and (m < 0 or m > 100) for m in macros):
        return False, "macro_range", False
    total = sum(m for m in (n.fat, n.carbs, n.protein, n.fiber, n.salt) if m is not None)
    if total > 105:
        return False, "sum_over_105", False
    if n.sat_fat is not None and n.fat is not None and n.sat_fat > n.fat + 0.5:
        return False, "sat_fat_gt_fat", False
    if n.sugars is not None and n.carbs is not None and n.sugars > n.carbs + 0.5:
        return False, "sugars_gt_carbs", False
    dev = atwater_deviation(n)
    if dev is not None and n.atwater is not None and n.atwater >= 5 and dev > 0.5:
        return False, "atwater", False
    for t in tags:
        if any(p in t for p in DROP_TAGS) and _tag_applies(t, n.source):
            return False, "off_error_tag", False
    warn = False
    if dev is not None and n.atwater is not None and n.atwater >= 5 and dev > 0.25:
        warn = True
    if n.kj is not None and n.kcal_direct and not (n.flags & 1):
        if abs(n.kj / KJ_PER_KCAL - n.kcal) / max(n.kcal, 20.0) > 0.15:
            warn = True
    if any(any(p in t for p in WARN_TAGS) and _tag_applies(t, n.source) for t in tags):
        warn = True
    return True, "", warn


def quality_score(n: Nutrients, flags: int, has_qty: bool, german_name: bool, last_modified: int | None, ref_time: int | None) -> int:
    q = 0
    q += 30 if n.kcal_direct else 0
    q += sum(10 for v in (n.protein, n.carbs, n.fat) if v is not None)
    q += sum(4 for v in (n.sugars, n.sat_fat, n.salt) if v is not None)
    q += 3 if n.fiber is not None else 0
    dev = atwater_deviation(n)
    q += 7 if dev is not None and dev <= 0.15 else 0
    q += 5 if has_qty else 0
    q += 5 if german_name else 0
    if last_modified and ref_time and ref_time - last_modified <= THREE_YEARS_S:
        q += 3
    q -= 15 if flags & BIT_WARNING else 0
    q -= 10 if flags & BIT_PREPARED else 0
    q -= 5 if flags & BIT_SERVING else 0
    return max(0, min(100, q))
