"""Reads `BLS_4_0_Daten_2025_DE.xlsx` (PLAN 5.7 steps 1–2).

Header assertions: the build reads values by exact column title (code, unit and German name, as in
the file of 2025-12, sha256 pinned in `food-data/basis/bls/SOURCE.md`). A missing or renamed column,
another unit or a changed code layout stops the build (`HeaderError`): a mis-read column would put
wrong values into every food, which no later gate could see reliably.

Cell values: numbers stay numbers; `TR` (trace) → 0; `-`, `<LOD`, `<LOQ`, `<LOD or <LOQ` and empty
cells → None (unknown, never 0). Anything else is a hard error.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field

CODE_COL = "BLS Code"
NAME_COL = "Lebensmittelbezeichnung"
NAME_EN_COL = "Food name"
NOTE_COL = "Hinweis"

#: component code → exact column title (unit in brackets) the build reads
COLUMNS: dict[str, str] = {
    "ENERCJ": "ENERCJ Energie (Kilojoule) [kJ/100g]",
    "ENERCC": "ENERCC Energie (Kilokalorien) [kcal/100g]",
    "WATER": "WATER Wasser [g/100g]",
    "PROT625": "PROT625 Protein (Nx6,25) [g/100g]",
    "FAT": "FAT Fett [g/100g]",
    "CHO": "CHO Kohlenhydrate, verfügbar [g/100g]",
    "FIBT": "FIBT Ballaststoffe, gesamt [g/100g]",
    "ALC": "ALC Alkohol (Ethanol) [g/100g]",
    "OA": "OA Organische Säuren, gesamt [g/100g]",
    "POLYL": "POLYL Zuckeralkohole, gesamt [g/100g]",
    "SUGAR": "SUGAR Zucker (Mono- und Disaccharide), gesamt [g/100g]",
    "OLSAC": "OLSAC Oligosaccharide, verfügbar [g/100g]",
    "FASAT": "FASAT Fettsäuren, gesättigt, gesamt [g/100g]",
    "NACL": "NACL Salz (Natriumchlorid) [g/100g]",
    "NA": "NA Natrium [mg/100g]",
    "K": "K Kalium [mg/100g]",
    "CA": "CA Calcium [mg/100g]",
    "MG": "MG Magnesium [mg/100g]",
    "FE": "FE Eisen [mg/100g]",
    "ZN": "ZN Zink [mg/100g]",
    "CHORL": "CHORL Cholesterin [mg/100g]",
    "VITA": "VITA Vitamin A, Retinol-Äquivalent (RE) [µg/100g]",
    "VITD": "VITD Vitamin D [µg/100g]",
    "VITE": "VITE Vitamin E (Alpha-Tocopherol) [mg/100g]",
    "VITC": "VITC Vitamin C [mg/100g]",
    "VITB12": "VITB12 Vitamin B12 (Cobalamine) [µg/100g]",
    "FOL": "FOL Folat-Äquivalent [µg/100g]",
}
#: micronutrient key of the app contract (MICRO_KEYS, src/db/food-types.ts) → BLS component
MICRO: dict[str, str] = {
    "na_mg": "NA",
    "k_mg": "K",
    "ca_mg": "CA",
    "mg_mg": "MG",
    "fe_mg": "FE",
    "zn_mg": "ZN",
    "chol_mg": "CHORL",
    "vit_a_ug": "VITA",
    "vit_d_ug": "VITD",
    "vit_e_mg": "VITE",
    "vit_c_mg": "VITC",
    "vit_b12_ug": "VITB12",
    "folate_ug": "FOL",
}
NULL_MARKERS = {"-", "<LOD", "<LOQ", "<LOD or <LOQ", ""}
TRACE_MARKERS = {"TR"}
CODE_RE = re.compile(r"^[A-Z][0-9A-Z]{6}$")
EXPECTED_ROWS = (7000, 7300)   # 7,140 foods in BLS 4.0 (2025)


class HeaderError(ValueError):
    """The workbook does not have the expected layout."""


class ValueFormatError(ValueError):
    """A cell holds something that is neither a number nor a known marker."""


@dataclass
class BlsFood:
    code: str
    name: str
    name_en: str
    values: dict[str, float | None]
    note: str = ""
    markers: dict[str, str] = field(default_factory=dict)   # component → original marker (TR, <LOD …)


def parse_value(raw: object, where: str) -> tuple[float | None, str | None]:
    """(value, marker) of one cell: numbers as float, TR → 0, null markers → None."""
    if raw is None:
        return None, None
    if isinstance(raw, bool):
        raise ValueFormatError(f"{where}: Wahrheitswert {raw!r}")
    if isinstance(raw, (int, float)):
        return float(raw), None
    s = str(raw).strip()
    if s in TRACE_MARKERS:
        return 0.0, s
    if s in NULL_MARKERS:
        return None, s or None
    try:
        return float(s.replace(",", ".")), None
    except ValueError:
        raise ValueFormatError(f"{where}: unbekannter Wert {s!r}") from None


def check_header(header: list[str]) -> dict[str, int]:
    """Column index of every needed column; HeaderError with all problems at once."""
    problems: list[str] = []
    index: dict[str, int] = {}
    pos = {title: i for i, title in enumerate(header) if title}
    for key, title in [("code", CODE_COL), ("name", NAME_COL), ("name_en", NAME_EN_COL)] + list(COLUMNS.items()):
        if title not in pos:
            similar = [h for h in header if h and h.split(" ")[0] == title.split(" ")[0]]
            problems.append(f"Spalte fehlt: {title!r}" + (f" (gefunden: {similar[:3]!r})" if similar else ""))
        else:
            index[key] = pos[title]
    if header[:3] != [CODE_COL, NAME_COL, NAME_EN_COL]:
        problems.append(f"erste Spalten {header[:3]!r} statt {[CODE_COL, NAME_COL, NAME_EN_COL]!r}")
    if NOTE_COL in pos:
        index["note"] = pos[NOTE_COL]
    if problems:
        raise HeaderError("BLS-Kopfzeile passt nicht: " + "; ".join(problems))
    return index


def read_rows(rows) -> list[BlsFood]:
    """Parses an iterator of rows (first row = header) into foods; strict about codes and values."""
    it = iter(rows)
    header = ["" if c is None else str(c).strip() for c in next(it)]
    idx = check_header(header)
    foods: list[BlsFood] = []
    seen: set[str] = set()
    for line, row in enumerate(it, start=2):
        row = list(row)
        if not any(c not in (None, "") for c in row):
            continue
        code = str(row[idx["code"]] or "").strip()
        if not CODE_RE.match(code):
            raise ValueFormatError(f"Zeile {line}: BLS-Code {code!r} hat nicht das Format A999999")
        if code in seen:
            raise ValueFormatError(f"Zeile {line}: BLS-Code {code} doppelt")
        seen.add(code)
        name = str(row[idx["name"]] or "").strip()
        if not name:
            raise ValueFormatError(f"Zeile {line}: {code} ohne Bezeichnung")
        values: dict[str, float | None] = {}
        markers: dict[str, str] = {}
        for comp in COLUMNS:
            cell = row[idx[comp]] if idx[comp] < len(row) else None
            v, m = parse_value(cell, f"Zeile {line} {code} {comp}")
            values[comp] = v
            if m:
                markers[comp] = m
        note = str(row[idx["note"]] or "").strip() if "note" in idx and idx["note"] < len(row) else ""
        foods.append(BlsFood(code, name, str(row[idx["name_en"]] or "").strip(), values, note, markers))
    return foods


def read_workbook(data: bytes) -> list[BlsFood]:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        ws = wb.worksheets[0]
        foods = read_rows(ws.iter_rows(values_only=True))
    finally:
        wb.close()
    return foods


def check_row_count(foods: list[BlsFood]) -> None:
    lo, hi = EXPECTED_ROWS
    if not lo <= len(foods) <= hi:
        raise HeaderError(f"{len(foods)} Lebensmittel gelesen, erwartet {lo}–{hi} (BLS 4.0: 7.140)")
