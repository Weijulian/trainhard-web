"""Nutrient reader for the Open Food Facts Parquet export (PLAN 5.6 reader A, written from the P1
facts and the exporter's `normalize_nutriments`).

The Hugging Face `food.parquet` has `nutriments` = list of structs
`{name, value, 100g, serving, unit, prepared_value, prepared_100g, prepared_serving, prepared_unit}`:

- `schema_version < 1003` (legacy flat keys): `100g`/`serving`/`prepared_*` are Open Food Facts'
  normalised values (g for nutrients, kcal for `energy-kcal`, kJ for `energy-kj`/`energy`, % vol
  for alcohol); `unit` is only the unit the contributor typed. No conversion.
- `schema_version >= 1003`: the exporter writes the `nutrition.aggregated_set` – as sold per
  100 g/100 ml → `100g`, per serving → `serving`, prepared → `prepared_100g`/`prepared_serving`;
  the value is in `unit`/`prepared_unit`, so it is converted (mg × 0.001, µg × 1e-6, kJ ↔ kcal).
  The per-nutrient `source` is not exported, so an estimated value cannot be told apart
  (`estimate_like` marks rows whose energy and macros all carry estimate-style decimals).

Common rules (PLAN 5.6): energy = kcal, else kJ ÷ 4.184 (bit0), else legacy `energy` ÷ 4.184 (bit0),
else Atwater 4/4/9/2 (+7 alcohol) (bit1); salt = salt, else sodium × 2.5; carbohydrates are EU
available carbohydrates (fibre never added); per-serving only → × 100 / serving quantity (bit3, not for
servings < 5 g); prepared only → taken (bit2); kJ typed as kcal (kcal ÷ Atwater ≈ 4.18 ± 0.35,
Atwater ≥ 20) → corrected (bit5).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

#: Parquet nutrient names used, and the column each is extracted to by `off/extract_off.sql`.
NUTRIENT_COLUMNS = {
    "energy-kcal": "n_kcal",
    "energy-kj": "n_kj",
    "energy": "n_energy",
    "fat": "n_fat",
    "saturated-fat": "n_sat_fat",
    "carbohydrates": "n_carbs",
    "sugars": "n_sugars",
    "fiber": "n_fiber",
    "proteins": "n_protein",
    "salt": "n_salt",
    "sodium": "n_sodium",
    "alcohol": "n_alcohol",
}

BIT_FROM_KJ = 1 << 0
BIT_ATWATER = 1 << 1
BIT_PREPARED = 1 << 2
BIT_SERVING = 1 << 3
BIT_WARNING = 1 << 4
BIT_KJ_AS_KCAL = 1 << 5
BIT_NOT_GERMAN = 1 << 6

KJ_PER_KCAL = 4.184
ALCOHOL_G_PER_VOL = 0.789  # g ethanol per 100 ml per % vol
MIN_SERVING_G = 5.0

_MASS = {"g": 1.0, "mg": 1e-3, "µg": 1e-6, "μg": 1e-6, "mcg": 1e-6, "ug": 1e-6, "kg": 1000.0}

#: (name, value field, unit field, per serving?) in order of preference
_SETS = (
    ("as_sold_100g", "100g", "unit", False),
    ("as_sold_serving", "serving", "unit", True),
    ("prepared_100g", "prepared_100g", "prepared_unit", False),
    ("prepared_serving", "prepared_serving", "prepared_unit", True),
)


@dataclass
class Nutrients:
    kcal: float | None = None
    fat: float | None = None
    sat_fat: float | None = None
    carbs: float | None = None
    sugars: float | None = None
    fiber: float | None = None
    protein: float | None = None
    salt: float | None = None
    alcohol_g: float | None = None
    kj: float | None = None  # kJ as given (for the kJ/kcal check), None if absent
    atwater: float | None = None
    flags: int = 0
    source: str | None = None  # chosen value set, None = no usable energy
    kcal_direct: bool = False  # energy given as kcal or kJ (not Atwater)
    estimate_like: bool = False


def _finite(v) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _convert(name: str, v: float | None, unit: str | None, legacy: bool) -> float | None:
    """Value in the nutrient's standard unit (g, kcal for energy-kcal, kJ for energy-kj/energy)."""
    if v is None or legacy:
        return v
    u = (unit or "").strip()
    ul = u.lower()
    if name == "energy-kcal":
        return v / KJ_PER_KCAL if ul == "kj" else v
    if name in ("energy-kj", "energy"):
        return v * KJ_PER_KCAL if ul == "kcal" else v
    if name == "alcohol":
        return v  # % vol
    return v * _MASS.get(ul, 1.0)


def _many_decimals(v: float | None) -> bool:
    """True if a float32 value carries more than 2 decimals (estimates from ingredients do,
    label values seldom)."""
    if v is None:
        return False
    return abs(v - round(v, 2)) > max(1e-6, abs(v) * 2e-7)


def atwater(protein: float | None, carbs: float | None, fat: float | None, fiber: float | None, alcohol_g: float | None) -> float | None:
    if protein is None or carbs is None or fat is None:
        return None
    return 4 * protein + 4 * carbs + 9 * fat + 2 * (fiber or 0.0) + 7 * (alcohol_g or 0.0)


def read_nutrients(structs: dict[str, dict | None], schema_version: int | None, serving_qty: float | None) -> Nutrients:
    """Nutrients per 100 g/ml from the extracted nutrient structs (name → struct or None)."""
    legacy = (schema_version or 0) < 1003
    sq = serving_qty if serving_qty is not None and serving_qty >= MIN_SERVING_G else None

    def value(name: str, field: str, unit_field: str, per_serving: bool) -> float | None:
        s = structs.get(name)
        if not s:
            return None
        v = _finite(s.get(field))
        if v is None:
            return None
        v = _convert(name, v, s.get(unit_field), legacy)
        if per_serving:
            v = v * 100.0 / sq if sq else None
        return v

    chosen = None
    for set_name, field, unit_field, per_serving in _SETS:
        if per_serving and sq is None:
            continue
        vals = {n: value(n, field, unit_field, per_serving) for n in NUTRIENT_COLUMNS}
        has_energy = any(vals[n] is not None for n in ("energy-kcal", "energy-kj", "energy"))
        has_macros = all(vals[n] is not None for n in ("proteins", "carbohydrates", "fat"))
        if has_energy or has_macros:
            chosen = (set_name, per_serving, vals)
            break
    out = Nutrients()
    if chosen is None:
        return out
    set_name, per_serving, v = chosen
    out.source = set_name
    if set_name.startswith("prepared"):
        out.flags |= BIT_PREPARED
    if per_serving:
        out.flags |= BIT_SERVING
    out.fat, out.sat_fat, out.carbs, out.sugars = v["fat"], v["saturated-fat"], v["carbohydrates"], v["sugars"]
    out.fiber, out.protein = v["fiber"], v["proteins"]
    out.salt = v["salt"] if v["salt"] is not None else (v["sodium"] * 2.5 if v["sodium"] is not None else None)
    out.alcohol_g = v["alcohol"] * ALCOHOL_G_PER_VOL if v["alcohol"] is not None else None
    out.atwater = atwater(out.protein, out.carbs, out.fat, out.fiber, out.alcohol_g)
    kj = v["energy-kj"] if v["energy-kj"] is not None else v["energy"]
    out.kj = kj
    if v["energy-kcal"] is not None:
        out.kcal = v["energy-kcal"]
        out.kcal_direct = True
        if (
            out.atwater is not None
            and out.atwater >= 20
            and 4.184 - 0.35 <= out.kcal / out.atwater <= 4.184 + 0.35
            and (kj is None or abs(kj - out.kcal) <= max(2.0, 0.02 * out.kcal))
        ):
            out.kcal = out.kcal / KJ_PER_KCAL  # kJ typed into the kcal field
            out.flags |= BIT_KJ_AS_KCAL
    elif kj is not None:
        out.kcal = kj / KJ_PER_KCAL
        out.kcal_direct = True
        out.flags |= BIT_FROM_KJ
    elif out.atwater is not None:
        out.kcal = out.atwater
        out.flags |= BIT_ATWATER
    if not legacy:
        main = [v["energy-kcal"] if v["energy-kcal"] is not None else kj, out.fat, out.carbs, out.protein]
        out.estimate_like = all(x is not None for x in main) and sum(_many_decimals(x) for x in main) >= 3
    return out
