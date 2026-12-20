"""Per-row rules of the off_at build (PLAN 5.5 „Per-row rules" and „Tiers", PLAN 5.6), pure and
tested. Input: one record of `off_rows.parquet` (columns of extract_off.sql) as a dict.

Tiers (PLAN 5.5 as amended by PLAN-WEB 3.1 #6/6.3: no tier 4, no `off_de`):
  1 = `en:austria` in countries_tags (P1: 23,315 rows)
  2 = Austrian GS1 prefix 90x/91x, not tier 1 (P1: 32,158 rows)
  3 = `en:germany` and Austrian context – the normalised brand appears in ≥ 3 products of tiers
      1 ∪ 2, or stores_tags names a chain that sells in Austria (P1: stores filled in 68,447 of the
      AT/DE rows, top: Spar, Hofer, Billa, Lidl …) – and kcal, protein, carbohydrates and fat present.
      Two refinements from the first full dry run (run 50685748778):
      - own brands of chains without stores in Austria (`FOREIGN_RETAIL_BRANDS`: Edeka, Rewe, ja!,
        K-Classic, Gut & Günstig, Migros, Coop …) never reach tier 3: a few mis-tagged Austrian
        scans pulled their whole German range in (Edeka 3,510 tier-3 rows against 8 in tier 1/2);
      - rows whose energy and macros carry estimate-style decimals (`estimate_like`, the HF export
        has no per-nutrient source) are dropped from tier 3 and carry the warning bit in tier 1/2.
Tier 1/2 rows with a name but no usable nutrients → `product_stub` (barcode lookup only).
"""
from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass, field

from common.gtin import OffKey, off_code_key, restricted_class
from common.normalize import clean_text, first_brand, norm, tidy_name
from common.nutrients import BIT_NOT_GERMAN, BIT_WARNING, NUTRIENT_COLUMNS, Nutrients, read_nutrients
from common.quality import check, quality_score
from common.search import product_search_text

AT_PREFIX = re.compile(r"(?:0?9[01][0-9]{11}|9[01][0-9]{6})")

#: Chains that sell in Austria (Austrian chains plus DACH chains with Austrian stores), as
#: normalised store names; a store matches when its normalised name is the key or starts with
#: the key and a space („billa plus", „spar gourmet", „dm drogerie markt").
AT_CHAINS = (
    "spar", "eurospar", "interspar", "spar gourmet", "billa", "billa plus", "merkur", "hofer", "lidl",
    "penny", "mpreis", "unimarkt", "adeg", "nah frisch", "bipa", "dm", "muller", "maximarkt",
    "sutterluty", "aldi sud", "denns", "denn s", "metro", "transgourmet", "t g",
)
_CHAIN_KEYS = tuple(sorted(set(AT_CHAINS), key=len, reverse=True))

#: Own brands of retail chains without stores in Austria, as normalised brands; a brand matches
#: when it is the key or starts with the key and a space („rewe bio", „k classic", „coop
#: naturaplan"). `FOREIGN_RETAIL_EXACT` matches whole brands only („ja" is REWE Germany's ja!,
#: while „ja naturlich" is REWE Austria's organic brand and must stay).
FOREIGN_RETAIL_BRANDS = (
    # Germany
    "edeka", "gut gunstig", "gut und gunstig", "rewe", "k classic", "k bio", "k take it veggie",
    "k favourites", "k purland", "k to go", "k free", "kaufland", "naturgut", "netto", "norma",
    "globus", "tegut", "marktkauf", "real quality", "real bio", "rossmann", "enerbio", "budni",
    # Switzerland
    "migros", "m classic", "m budget", "coop", "prix garantie", "naturaplan", "denner", "qualite prix",
    # Benelux, France, Italy, Spain, United Kingdom
    "albert heijn", "ah", "jumbo", "delhaize", "colruyt", "carrefour", "auchan", "leclerc",
    "marque repere", "casino", "intermarche", "monoprix", "conad", "eurospin", "esselunga",
    "hacendado", "mercadona", "tesco", "sainsbury s", "asda", "waitrose", "marks spencer",
)
FOREIGN_RETAIL_EXACT = ("ja", "real", "dia")
_FOREIGN_KEYS = tuple(sorted(set(FOREIGN_RETAIL_BRANDS), key=len, reverse=True))

_ML = re.compile(r"\d\s*(?:ml|cl|dl|l|liter|litre)\b", re.I)


def at_chain(stores) -> bool:
    for s in stores or ():
        n = norm(s if isinstance(s, str) else "")
        if not n:
            continue
        for k in _CHAIN_KEYS:
            if n == k or n.startswith(k + " "):
                return True
    return False


def foreign_retail_brand(nb: str) -> bool:
    """True if the normalised brand is the own brand of a chain without Austrian stores."""
    if not nb:
        return False
    if nb in FOREIGN_RETAIL_EXACT:
        return True
    return any(nb == k or nb.startswith(k + " ") for k in _FOREIGN_KEYS)


def tier_base(code: str, c_at: bool | None) -> int | None:
    """1 (tagged Austria), 2 (Austrian GS1 prefix), 3 (Germany: still needs context), None."""
    if c_at:
        return 1
    if AT_PREFIX.fullmatch(code or ""):
        return 2
    return 3


def to_float(v) -> float | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        f = float(v)
    else:
        s = str(v).strip().replace(",", ".")
        try:
            f = float(s)
        except ValueError:
            return None
    return f if math.isfinite(f) else None


def pick_name(rec: dict) -> tuple[str | None, str | None]:
    """(raw name, language) in the order de > main > en > first other (PLAN 5.5)."""
    if rec.get("name_de"):
        return rec["name_de"], "de"
    if rec.get("name_main"):
        return rec["name_main"], (rec.get("lang") or "").lower() or None
    if rec.get("name_en"):
        return rec["name_en"], "en"
    other = rec.get("name_other")
    if isinstance(other, dict) and other.get("text"):
        return other["text"], (other.get("lang") or "").lower() or None
    return None, None


def is_ml(rec: dict) -> bool:
    if (rec.get("nutrition_data_per") or "").lower() == "100ml":
        return True
    if (rec.get("product_quantity_unit") or "").strip().lower() in ("ml", "cl", "dl", "l"):
        return True
    return bool(_ML.search(rec.get("quantity") or ""))


def pop_of(scans) -> int:
    s = scans if isinstance(scans, int) and scans > 0 else 0
    return min(255, int(math.floor(20 * math.log1p(s) + 0.5)))


def to_int(v: float | None, factor: float) -> int | None:
    return None if v is None else int(math.floor(v * factor + 0.5))


def group_key(name: str, brand: str | None, kcal: float, quantity: str | None) -> str:
    return "\x1f".join((norm(name), norm(brand), str(int(math.floor(kcal + 0.5))), norm(quantity)))


def hash64(key: str) -> int:
    """Signed 64-bit group id (grp) of a near-duplicate key (PLAN 5.6)."""
    return int.from_bytes(hashlib.blake2b(key.encode("utf-8"), digest_size=8).digest(), "big", signed=True)


@dataclass
class Row:
    gtin: int
    code: str
    kind: str  # 'product' | 'stub'
    code_kind: str  # 'ean8' | 'upce' | 'gtin'
    name: str
    brand: str | None
    quantity: str | None
    tier: int
    last_modified: int | None
    scans: int = 0
    completeness: float = 0.0
    popularity_key: int = 0
    basis: int = 0
    package_qty: float | None = None
    serving_qty: float | None = None
    serving_label: str | None = None
    kcal_x10: int = 0
    fat_dg: int | None = None
    sat_fat_dg: int | None = None
    carbs_dg: int | None = None
    sugars_dg: int | None = None
    fiber_dg: int | None = None
    protein_dg: int | None = None
    salt_mg: int | None = None
    q: int = 0
    pop: int = 0
    flags: int = 0
    search_text: str = ""
    nkey: str = ""
    rclass: str | None = None
    name_lang: str | None = None
    estimate_like: bool = False
    stub_reason: str = ""
    extra: dict = field(default_factory=dict)


@dataclass
class Context:
    tier12_brands: dict[str, int]
    heads: list[str]
    ref_time: int | None


def nutrient_structs(rec: dict) -> dict[str, dict | None]:
    return {name: rec.get(col) for name, col in NUTRIENT_COLUMNS.items()}


def process(rec: dict, ctx: Context) -> tuple[Row | None, str]:
    """One OFF record → (Row, '') or (None, drop reason). A Row of kind 'stub' goes to product_stub."""
    code = rec.get("code") or ""
    key, why = off_code_key(code)
    if key is None:
        return None, why
    tier = tier_base(code, rec.get("c_at"))
    raw_name, lang = pick_name(rec)
    brand = first_brand(rec.get("brands"))
    name = tidy_name(raw_name, brand)
    if not name or not norm(name):
        return None, "no_name"
    quantity = clean_text(rec.get("quantity"), 40)
    last_modified = rec.get("last_modified_t") if isinstance(rec.get("last_modified_t"), int) else None

    def stub(reason: str) -> tuple[Row | None, str]:
        if tier in (1, 2):
            return _base(key, code, "stub", name, brand, quantity, tier, last_modified, rec, reason), ""
        return None, reason

    if tier == 3:
        if not rec.get("c_de"):
            return None, "not_selected"
        nb = norm(brand)
        if foreign_retail_brand(nb):
            return None, "tier3_foreign_brand"
        if not ((nb and ctx.tier12_brands.get(nb, 0) >= 3) or at_chain(rec.get("stores_tags"))):
            return None, "tier3_no_context"
    if rec.get("no_nutrition_data"):
        return stub("no_nutrition_data")
    serving_qty = to_float(rec.get("serving_quantity"))
    if serving_qty is not None and not (0 < serving_qty <= 2000):
        serving_qty = None
    n: Nutrients = read_nutrients(nutrient_structs(rec), rec.get("schema_version"), serving_qty)
    if n.kcal is None:
        return stub("no_energy")
    keep, reason, warn = check(n, rec.get("dq_errors"))
    if not keep:
        return stub(reason)
    if tier == 3 and (not n.kcal_direct or any(v is None for v in (n.protein, n.carbs, n.fat))):
        return None, "tier3_incomplete"
    if tier == 3 and n.estimate_like:
        return None, "tier3_estimate_like"
    row = _base(key, code, "product", name, brand, quantity, tier, last_modified, rec, "")
    pq = to_float(rec.get("product_quantity"))
    unit = (rec.get("product_quantity_unit") or "").strip().lower()
    if pq is not None and 0 < pq <= 30000 and unit in ("", "g", "ml"):
        row.package_qty = round(pq, 2)
    row.serving_qty = round(serving_qty, 2) if serving_qty is not None else None
    row.serving_label = clean_text(rec.get("serving_size"), 40)
    row.basis = 1 if is_ml(rec) else 0
    row.kcal_x10 = to_int(n.kcal, 10) or 0
    row.fat_dg = to_int(n.fat, 10)
    row.sat_fat_dg = to_int(n.sat_fat, 10)
    row.carbs_dg = to_int(n.carbs, 10)
    row.sugars_dg = to_int(n.sugars, 10)
    row.fiber_dg = to_int(n.fiber, 10)
    row.protein_dg = to_int(n.protein, 10)
    row.salt_mg = to_int(n.salt, 1000)
    flags = n.flags
    if warn or n.estimate_like:
        flags |= BIT_WARNING
    german = lang == "de"
    if not german:
        flags |= BIT_NOT_GERMAN
    row.flags = flags
    row.q = quality_score(n, flags, row.package_qty is not None or row.serving_qty is not None, german, last_modified, ctx.ref_time)
    row.search_text = product_search_text(name, brand, ctx.heads)
    row.nkey = group_key(name, brand, n.kcal, quantity)
    row.estimate_like = n.estimate_like
    row.name_lang = lang
    return row, ""


def _base(key: OffKey, code: str, kind: str, name: str, brand, quantity, tier: int, last_modified, rec: dict, reason: str) -> Row:
    scans = rec.get("unique_scans_n")
    scans = scans if isinstance(scans, int) and scans > 0 else 0
    comp = rec.get("completeness")
    pk = rec.get("popularity_key")
    return Row(
        gtin=key.key,
        code=code,
        kind=kind,
        code_kind=key.kind,
        name=name,
        brand=brand,
        quantity=quantity,
        tier=tier,
        last_modified=last_modified,
        scans=scans,
        completeness=float(comp) if isinstance(comp, (int, float)) and math.isfinite(comp) else 0.0,
        popularity_key=pk if isinstance(pk, int) else 0,
        pop=pop_of(scans),
        rclass=restricted_class(key.gtin14),
        stub_reason=reason,
    )
