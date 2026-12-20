"""Writing the off_at pack exactly per `food-data/schema/off.sql` (PLAN 5.8 as amended by PLAN-WEB
4.4) and fitting it into the size budget (PLAN-WEB 4.5).

Build rules: the frozen DDL verbatim, `page_size = 4096`, `journal_mode = DELETE`, rows in key
order, `meta` in key order, `VACUUM`; no FTS, no extra table, column or index. Same rows and meta →
byte-identical file.

Budget: ≤ 15 MB (15,000,000 bytes). Above it, tier-3 rows are dropped by ascending
(pop, q, completeness, popularity key, then the larger GTIN first) – the largest tier-3 prefix of
the keep order that fits is found by bisection over real builds. Tiers 1 + 2 (with the stubs)
alone above 13 MB → the build fails (gate 8).
"""
from __future__ import annotations

import collections
import json
import sqlite3
from pathlib import Path
from typing import Callable, Sequence

SCHEMA_DIR = Path(__file__).resolve().parents[2] / "schema"

PRODUCT_COLUMNS = (
    "gtin", "name", "brand", "quantity", "basis", "package_qty", "serving_qty", "serving_label",
    "kcal_x10", "fat_dg", "sat_fat_dg", "carbs_dg", "sugars_dg", "fiber_dg", "protein_dg", "salt_mg",
    "tier", "q", "pop", "grp", "flags", "img", "last_modified", "search_text",
)
STUB_COLUMNS = ("gtin", "name", "brand", "quantity", "last_modified")

BUDGET_BYTES = 15_000_000
TIER12_LIMIT_BYTES = 13_000_000


def off_ddl() -> str:
    return (SCHEMA_DIR / "off.sql").read_text(encoding="utf-8")


def keep_order_key(p: dict) -> tuple:
    """Sort key: most worth keeping first (tier-3 trimming drops from the end)."""
    return (-p["pop"], -p["q"], -p["completeness"], -p["popularity_key"], p["gtin"])


def assign_groups(products: Sequence[dict], hash64: Callable[[str], int]) -> int:
    """Sets `grp` = hash64(near-duplicate key) for keys shared by ≥ 2 rows, else None.
    Returns the number of rows in groups."""
    counts = collections.Counter(p["nkey"] for p in products)
    n = 0
    for p in products:
        if counts[p["nkey"]] >= 2:
            p["grp"] = hash64(p["nkey"])
            n += 1
        else:
            p["grp"] = None
    return n


def write_pack(path: Path, products: Sequence[dict], stubs: Sequence[dict], meta: dict[str, str]) -> int:
    """Writes the pack; returns its size in bytes."""
    for p in (path, path.with_name(path.name + "-journal")):
        p.unlink(missing_ok=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, isolation_level=None)
    try:
        con.execute("PRAGMA page_size = 4096")
        con.execute("PRAGMA journal_mode = DELETE")
        con.executescript(off_ddl())
        con.execute("BEGIN")
        marks = ", ".join("?" for _ in PRODUCT_COLUMNS)
        con.executemany(
            f"INSERT INTO product ({', '.join(PRODUCT_COLUMNS)}) VALUES ({marks})",
            ([p.get(c) for c in PRODUCT_COLUMNS] for p in sorted(products, key=lambda r: r["gtin"])),
        )
        con.executemany(
            f"INSERT INTO product_stub ({', '.join(STUB_COLUMNS)}) VALUES (?, ?, ?, ?, ?)",
            ([s.get(c) for c in STUB_COLUMNS] for s in sorted(stubs, key=lambda r: r["gtin"])),
        )
        for k in sorted(meta):
            con.execute("INSERT INTO meta (key, value) VALUES (?, ?)", (k, str(meta[k])))
        con.execute("COMMIT")
        con.execute("VACUUM")
        mode = con.execute("PRAGMA journal_mode").fetchone()[0]
        if str(mode).lower() != "delete":
            raise RuntimeError(f"journal_mode {mode}")
    finally:
        con.close()
    return path.stat().st_size


def rows_by_tier(products: Sequence[dict], stubs: Sequence[dict]) -> str:
    c = collections.Counter(str(p["tier"]) for p in products)
    out = {t: c.get(t, 0) for t in ("1", "2", "3")}
    out["stub"] = len(stubs)
    return json.dumps(out, sort_keys=True, separators=(",", ":"))


def fit(
    path: Path,
    base: Sequence[dict],
    tier3: Sequence[dict],
    stubs: Sequence[dict],
    meta_for: Callable[[list[dict], Sequence[dict]], dict[str, str]],
    hash64: Callable[[str], int],
    budget: int = BUDGET_BYTES,
    tier12_limit: int = TIER12_LIMIT_BYTES,
    log: Callable[[str], None] = print,
) -> dict:
    """Builds the largest pack ≤ budget: all of `base` (tiers 1 + 2) and stubs, plus the first N
    rows of `tier3` in keep order. Returns {bytes, kept3, trimmed3, base_bytes, builds, products}."""
    order = sorted(tier3, key=keep_order_key)
    builds = 0

    def build(n: int) -> tuple[int, list[dict]]:
        nonlocal builds
        builds += 1
        products = list(base) + order[:n]
        assign_groups(products, hash64)
        size = write_pack(path, products, stubs, meta_for(products, stubs))
        log(f"  Build {builds}: Stufe 3 {n:,}/{len(order):,} Zeilen → {size:,} Bytes")
        return size, products

    size, products = build(len(order))
    if size <= budget:
        return {"bytes": size, "kept3": len(order), "trimmed3": 0, "base_bytes": None, "builds": builds, "products": products}
    base_size, _ = build(0)
    if base_size > tier12_limit:
        raise SystemExit(f"Stufen 1+2 allein {base_size:,} Bytes > {tier12_limit:,} – Gate 8 (Budget) schlägt fehl")
    lo, hi = 0, len(order)  # size(lo) <= budget < size(hi)
    per_row = (size - base_size) / max(1, len(order))
    guess = int((budget - base_size) / per_row) if per_row > 0 else 0
    guess = max(lo + 1, min(hi - 1, guess))
    sizes = {len(order): size, 0: base_size}
    while hi - lo > 1:
        mid = guess if guess is not None and lo < guess < hi else (lo + hi) // 2
        guess = None
        s, _ = build(mid)
        sizes[mid] = s
        if s <= budget:
            lo = mid
            # step towards the budget with the measured slope
            slope = (sizes[hi] - s) / (hi - mid)
            g = mid + int((budget - s) / slope) if slope > 0 else None
            if g is not None and lo < g < hi and hi - lo > 64:
                guess = g
        else:
            hi = mid
            slope = (s - sizes[lo]) / (mid - lo) if mid > lo else None
            g = lo + int((budget - sizes[lo]) / slope) if slope else None
            if g is not None and lo < g < hi and hi - lo > 64:
                guess = g
    final_size, products = build(lo)
    if final_size > budget:
        raise SystemExit(f"Paket {final_size:,} Bytes > Budget {budget:,}")
    return {"bytes": final_size, "kept3": lo, "trimmed3": len(order) - lo, "base_bytes": base_size, "builds": builds, "products": products}
