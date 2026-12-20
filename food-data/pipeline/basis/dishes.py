"""Austrian dishes computed from BLS ingredients (PLAN 5.7 step 4, `curated/dishes/*.toml`).

Method (documented in curated/README.md): every ingredient is a BLS food in the state it goes into the
dish (raw meat, cooked pasta …) with the grams of one recipe; frying fat is listed with the amount the
food takes up, not the amount in the pan. The finished weight `yield_g` (after cooking losses or gains
of water) turns the recipe totals into values per 100 g:

    value_per_100g = Σ (grams_i / 100 × value_i) × 100 / yield_g

A nutrient stays unknown (None) when ingredients without a value make up more than 10 % of the raw
recipe weight; otherwise missing values count as 0. Vitamin losses by heat are not modelled (stated
in the report). `dish_component` stores each ingredient as grams per 100 g of the finished dish.
"""
from __future__ import annotations

from dataclasses import dataclass

from basis.curated import Dish

NUTRIENTS = ["ENERCC", "PROT625", "FAT", "FASAT", "CHO", "SUGAR", "FIBT", "NACL", "ALC", "WATER"]
MISSING_SHARE_MAX = 0.10


class DishError(ValueError):
    pass


@dataclass
class DishValues:
    values: dict[str, float | None]          # per 100 g finished dish (BLS component codes)
    components: list[tuple[str, float]]      # (BLS code, grams per 100 g dish)
    raw_total_g: float


def compute(dish: Dish, bls_values: dict[str, dict[str, float | None]], extra: list[str]) -> DishValues:
    raw_total = sum(g for _, g, _ in dish.ingredients)
    out: dict[str, float | None] = {}
    for comp in NUTRIENTS + extra:
        total = 0.0
        missing = 0.0
        for code, grams, _ in dish.ingredients:
            if code not in bls_values:
                raise DishError(f"{dish.id}: Zutat {code} fehlt im BLS")
            v = bls_values[code].get(comp)
            if v is None:
                missing += grams
            else:
                total += grams / 100.0 * v
        out[comp] = None if missing / raw_total > MISSING_SHARE_MAX else total * 100.0 / dish.yield_g
    if out["ENERCC"] is None:
        raise DishError(f"{dish.id}: Energie unbekannt (Zutaten ohne Energie > 10 %)")
    if not 0 < out["ENERCC"] <= 900:
        raise DishError(f"{dish.id}: {out['ENERCC']:.0f} kcal/100 g unplausibel")
    comps: dict[str, float] = {}
    for code, grams, _ in dish.ingredients:
        comps[code] = comps.get(code, 0.0) + grams * 100.0 / dish.yield_g
    return DishValues(out, sorted(comps.items()), raw_total)
