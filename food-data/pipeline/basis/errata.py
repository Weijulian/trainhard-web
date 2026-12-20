"""Errata of BLS 4.0 (PLAN 5.7 step 3) and the Atwater plausibility check.

`food-data/basis/errata/bls40-2026-08.toml` holds the corrections; the expected counts in it are
asserted, so a corrected future BLS file cannot get the same correction twice.
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from basis.bls_reader import BlsFood

ATWATER_MIN_SHARE = 0.95
#: |kcal − Atwater| within max(ATWATER_ABS_KCAL, ATWATER_REL × max(kcal, Atwater)) counts as plausible
ATWATER_ABS_KCAL = 5.0
ATWATER_REL = 0.10


class ErrataError(ValueError):
    pass


@dataclass
class ErrataResult:
    olsac_corrected: int = 0
    dropped: dict[str, list[str]] = field(default_factory=dict)   # code → components set to None
    excluded: list[str] = field(default_factory=list)              # codes without energy afterwards


def load(path: Path) -> dict:
    with path.open("rb") as f:
        return tomllib.load(f)


def apply(foods: list[BlsFood], errata: dict, source_sha256: str | None = None) -> ErrataResult:
    if source_sha256 and errata.get("source_sha256") and errata["source_sha256"] != source_sha256:
        raise ErrataError(f"Errata {errata.get('id')} gelten für sha256 {errata['source_sha256']}, nicht {source_sha256}")
    res = ErrataResult()
    oe = errata.get("olsac_energy")
    if oe:
        for f in foods:
            ol = f.values.get("OLSAC")
            if ol and ol > 0:
                for comp, per_g in (("ENERCC", oe["kcal_per_g"]), ("ENERCJ", oe["kj_per_g"])):
                    if f.values.get(comp) is not None:
                        f.values[comp] = round(max(0.0, f.values[comp] - per_g * ol), 4)
                res.olsac_corrected += 1
        if "expected_foods" in oe and res.olsac_corrected != oe["expected_foods"]:
            raise ErrataError(f"OLSAC-Korrektur: {res.olsac_corrected} Lebensmittel, erwartet {oe['expected_foods']}")
    by_code = {f.code: f for f in foods}
    for block in errata.get("drop_values", []):
        missing = [c for c in block["codes"] if c not in by_code]
        if missing:
            raise ErrataError(f"Errata-Codes nicht im BLS: {missing}")
        for c in block["codes"]:
            for comp in block["components"]:
                by_code[c].values[comp] = None
            res.dropped[c] = list(block["components"])
    res.excluded = [f.code for f in foods if f.values.get("ENERCC") is None]
    return res


def atwater_kcal(v: dict[str, float | None]) -> float:
    g = lambda k: v.get(k) or 0.0  # noqa: E731
    return 4 * g("PROT625") + 4 * g("CHO") + 9 * g("FAT") + 7 * g("ALC") + 2 * g("FIBT")


def atwater_ok(v: dict[str, float | None]) -> bool:
    kcal = v.get("ENERCC")
    if kcal is None:
        return True
    at = atwater_kcal(v)
    return abs(kcal - at) <= max(ATWATER_ABS_KCAL, ATWATER_REL * max(kcal, at))


def atwater_share(foods: list[BlsFood]) -> tuple[float, list[str]]:
    """Share of foods with energy whose kcal agree with 4/4/9/7/2 (catches a mis-read column)."""
    with_energy = [f for f in foods if f.values.get("ENERCC") is not None]
    bad = [f.code for f in with_energy if not atwater_ok(f.values)]
    share = 1.0 - len(bad) / len(with_energy) if with_energy else 0.0
    return share, bad
