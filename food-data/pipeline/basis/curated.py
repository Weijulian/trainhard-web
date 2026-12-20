"""The curated Austrian layer (`food-data/basis/curated/`, PLAN 5.7 step 4): loading and format lint.

All files are UTF-8 CSV with a header row (comment lines start with `#`), plus one TOML file per
dish in `dishes/`. The format is described in `food-data/basis/curated/README.md`. `lint()` returns
every problem at once; the build refuses to run with any (pytest runs the same lint).

Checks that need the BLS data (every referenced code exists, has energy, prefixes match codes) are
done by `check_against_bls()` in the build on the runner.
"""
from __future__ import annotations

import csv
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from basis.searchtext import norm

BLS_CODE_RE = re.compile(r"^[A-Z][0-9A-Z]{6}$")
DISH_ID_RE = re.compile(r"^eg:[a-z0-9]+(?:-[a-z0-9]+)*$")
PREFIX_RE = re.compile(r"^[A-Z][0-9A-Z]{0,6}$")
KEY_RE = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)*$")
#: label ends with the quantity: „(125 g)“, „(200 ml)“, „(0,5 l)“
QTY_RE = re.compile(r"\((\d+(?:,\d+)?)\s*(g|ml|l)\)$")
REGIONS = {"AT", "DE", "CH", "ALL"}
SOURCES = {"bls", "eg"}
GROUP_LETTERS = set("BCDEFGHKMNPQRSTUVWXY")

FILES = {
    "display_names": ("display_names.csv", ["id", "name", "rank", "terms"]),
    "aliases": ("aliases.csv", ["id", "alias", "region"]),
    "synonyms": ("synonyms.csv", ["group", "term", "region"]),
    "term_boost": ("term_boost.csv", ["term", "code_prefix", "boost"]),
    "portions": ("portions.csv", ["id", "key", "label", "qty", "default", "source"]),
    "unit_defaults": ("unit_defaults.csv", ["code_prefix", "label", "qty", "source"]),
    "liquids": ("liquids.csv", ["pattern", "density", "note"]),
}


@dataclass
class Dish:
    id: str
    name: str
    rank: int
    grp: str
    aliases: list[str]
    terms: list[str]
    servings: float
    yield_g: float
    portion_label: str
    portion_g: float
    recipe_de: str
    ingredients: list[tuple[str, float, str]]   # (BLS code, grams as listed, note)
    file: str


@dataclass
class Curated:
    display_names: list[dict] = field(default_factory=list)
    aliases: list[dict] = field(default_factory=list)
    synonyms: list[dict] = field(default_factory=list)
    term_boost: list[dict] = field(default_factory=list)
    portions: list[dict] = field(default_factory=list)
    unit_defaults: list[dict] = field(default_factory=list)
    liquids: list[dict] = field(default_factory=list)
    dishes: list[Dish] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def synonym_groups(self) -> dict[int, list[str]]:
        """group → normalised terms (sorted, unique), as stored in the pack."""
        out: dict[int, list[str]] = {}
        for r in self.synonyms:
            t = norm(r["term"])
            lst = out.setdefault(int(r["group"]), [])
            if t not in lst:
                lst.append(t)
        return {g: sorted(v) for g, v in sorted(out.items())}


def read_csv(path: Path, columns: list[str], problems: list[str]) -> list[dict]:
    if not path.is_file():
        problems.append(f"{path.name}: Datei fehlt")
        return []
    text = path.read_text(encoding="utf-8")
    if "\r" in text:
        problems.append(f"{path.name}: Windows-Zeilenenden")
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    rows = list(csv.reader(lines))
    if not rows or rows[0] != columns:
        problems.append(f"{path.name}: Kopfzeile {rows[0] if rows else None!r} statt {columns!r}")
        return []
    out = []
    for n, r in enumerate(rows[1:], start=2):
        if len(r) != len(columns):
            problems.append(f"{path.name} Datenzeile {n}: {len(r)} Felder statt {len(columns)}: {r!r}")
            continue
        if any(v != v.strip() for v in r):
            problems.append(f"{path.name} Datenzeile {n}: Leerzeichen am Rand: {r!r}")
        out.append(dict(zip(columns, r)))
    return out


def _num(v: str, where: str, problems: list[str], lo: float | None = None, hi: float | None = None) -> float | None:
    try:
        x = float(v)
    except ValueError:
        problems.append(f"{where}: keine Zahl {v!r}")
        return None
    if (lo is not None and x < lo) or (hi is not None and x > hi):
        problems.append(f"{where}: {x} außerhalb {lo}–{hi}")
    return x


def label_qty_ok(label: str, qty: float) -> bool:
    m = QTY_RE.search(label)
    if not m:
        return False
    n = float(m.group(1).replace(",", "."))
    unit = m.group(2)
    return abs((n * 1000 if unit == "l" else n) - qty) < 1e-6


def is_food_ref(s: str) -> bool:
    return bool(BLS_CODE_RE.match(s) or DISH_ID_RE.match(s))


def load_dish(path: Path, problems: list[str]) -> Dish | None:
    where = f"dishes/{path.name}"
    try:
        with path.open("rb") as f:
            d = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        problems.append(f"{where}: TOML-Fehler {e}")
        return None
    need = ["id", "name", "rank", "servings", "yield_g", "recipe_de", "portion", "ingredients"]
    missing = [k for k in need if k not in d]
    if missing:
        problems.append(f"{where}: Schlüssel fehlen: {missing}")
        return None
    unknown = set(d) - set(need) - {"grp", "aliases", "terms"}
    if unknown:
        problems.append(f"{where}: unbekannte Schlüssel {sorted(unknown)}")
    if not DISH_ID_RE.match(str(d["id"])) or d["id"] != "eg:" + path.stem:
        problems.append(f"{where}: id {d['id']!r} muss 'eg:{path.stem}' sein")
    if not isinstance(d["rank"], int) or not 1 <= d["rank"] <= 100:
        problems.append(f"{where}: rank 1–100")
    grp = d.get("grp", "Y")
    if grp not in GROUP_LETTERS:
        problems.append(f"{where}: grp {grp!r} ist keine BLS-Hauptgruppe")
    if not isinstance(d["yield_g"], (int, float)) or d["yield_g"] <= 0:
        problems.append(f"{where}: yield_g > 0")
        return None
    if not isinstance(d["servings"], (int, float)) or d["servings"] <= 0:
        problems.append(f"{where}: servings > 0")
    if len(str(d["recipe_de"]).strip()) < 40:
        problems.append(f"{where}: recipe_de zu kurz (Rezept in eigenen Worten dokumentieren)")
    portion = d["portion"]
    if not isinstance(portion, dict) or not {"label", "grams"} <= set(portion):
        problems.append(f"{where}: portion = {{ label, grams }}")
        return None
    ings = []
    seen = set()
    for i, ing in enumerate(d["ingredients"]):
        if not isinstance(ing, dict) or "food" not in ing or "grams" not in ing:
            problems.append(f"{where}: Zutat {i + 1} braucht food und grams")
            continue
        if not BLS_CODE_RE.match(str(ing["food"])):
            problems.append(f"{where}: Zutat {ing['food']!r} ist kein BLS-Code")
        if ing["food"] in seen:
            problems.append(f"{where}: Zutat {ing['food']} doppelt (zusammenfassen)")
        seen.add(ing["food"])
        if not isinstance(ing["grams"], (int, float)) or ing["grams"] <= 0:
            problems.append(f"{where}: Zutat {ing['food']} grams > 0")
            continue
        ings.append((str(ing["food"]), float(ing["grams"]), str(ing.get("note", ""))))
    total = sum(g for _, g, _ in ings)
    if ings and not 0.4 <= total / d["yield_g"] <= 3.0:
        problems.append(f"{where}: Zutaten {total} g zu fertig {d['yield_g']} g – Verhältnis unplausibel")
    if not ings:
        problems.append(f"{where}: keine Zutaten")
    for a in d.get("aliases", []):
        if not str(a).strip():
            problems.append(f"{where}: leerer Alias")
    return Dish(
        id=str(d["id"]), name=str(d["name"]).strip(), rank=int(d["rank"]), grp=grp,
        aliases=[str(a).strip() for a in d.get("aliases", [])], terms=[str(t).strip() for t in d.get("terms", [])],
        servings=float(d["servings"]), yield_g=float(d["yield_g"]), portion_label=str(portion["label"]).strip(),
        portion_g=float(portion["grams"]), recipe_de=str(d["recipe_de"]).strip(), ingredients=ings, file=path.name,
    )


def load(curated_dir: Path) -> Curated:
    c = Curated()
    p = c.problems
    for attr, (fname, cols) in FILES.items():
        setattr(c, attr, read_csv(curated_dir / fname, cols, p))
    for path in sorted((curated_dir / "dishes").glob("*.toml")):
        d = load_dish(path, p)
        if d:
            c.dishes.append(d)
    lint(c)
    return c


def lint(c: Curated) -> None:
    p = c.problems
    dish_ids = {d.id for d in c.dishes}
    seen: set[str] = set()
    names: dict[str, str] = {}
    for r in c.display_names:
        w = f"display_names.csv {r['id']}"
        if not BLS_CODE_RE.match(r["id"]):
            p.append(f"{w}: kein BLS-Code")
        if r["id"] in seen:
            p.append(f"{w}: doppelt")
        seen.add(r["id"])
        if not r["name"] or len(r["name"]) > 60:
            p.append(f"{w}: Name leer oder länger als 60 Zeichen")
        rank = _num(r["rank"], w, p, 1, 100)
        if rank is not None and rank != int(rank):
            p.append(f"{w}: rank ganzzahlig")
        key = norm(r["name"])
        if key in names and names[key] != r["id"]:
            p.append(f"{w}: gleicher Kurzname wie {names[key]} ({r['name']!r}) – eindeutig machen")
        names[key] = r["id"]
        for t in r["terms"].split():
            if not norm(t):
                p.append(f"{w}: leerer Suchbegriff {t!r}")
    pairs = set()
    for r in c.aliases:
        w = f"aliases.csv {r['id']} {r['alias']!r}"
        if not is_food_ref(r["id"]):
            p.append(f"{w}: id ist weder BLS-Code noch eg:<gericht>")
        if r["id"].startswith("eg:") and r["id"] not in dish_ids:
            p.append(f"{w}: Gericht {r['id']} gibt es nicht")
        if r["region"] not in REGIONS:
            p.append(f"{w}: Region {r['region']!r} nicht in {sorted(REGIONS)}")
        if not norm(r["alias"]):
            p.append(f"{w}: Alias normalisiert leer")
        if (r["id"], norm(r["alias"])) in pairs:
            p.append(f"{w}: doppelt")
        pairs.add((r["id"], norm(r["alias"])))
    groups: dict[str, set[str]] = {}
    for r in c.synonyms:
        w = f"synonyms.csv Gruppe {r['group']} {r['term']!r}"
        if not r["group"].isdigit() or int(r["group"]) < 1:
            p.append(f"{w}: Gruppe muss eine positive ganze Zahl sein")
            continue
        if r["region"] not in REGIONS:
            p.append(f"{w}: Region {r['region']!r}")
        t = norm(r["term"])
        if not t:
            p.append(f"{w}: leer")
        if len(t) < 3:
            p.append(f"{w}: Synonym unter 3 Zeichen würde nur ganze Wörter treffen – vermeiden")
        if t in groups.setdefault(r["group"], set()):
            p.append(f"{w}: doppelt in der Gruppe")
        groups[r["group"]].add(t)
    for g, terms in groups.items():
        if len(terms) < 2:
            p.append(f"synonyms.csv Gruppe {g}: braucht mindestens zwei verschiedene Begriffe")
    nums = sorted(int(g) for g in groups if g.isdigit())
    if nums and nums != list(range(1, len(nums) + 1)):
        p.append("synonyms.csv: Gruppennummern lückenlos 1…n vergeben")
    tb = set()
    for r in c.term_boost:
        w = f"term_boost.csv {r['term']!r} {r['code_prefix']}"
        if not norm(r["term"]) or norm(r["term"]) != r["term"]:
            p.append(f"{w}: term muss normalisiert sein (norm({r['term']!r}) = {norm(r['term'])!r})")
        if not PREFIX_RE.match(r["code_prefix"]):
            p.append(f"{w}: kein BLS-Code-Präfix")
        _num(r["boost"], w, p, 0.01, 1.0)
        if (r["term"], r["code_prefix"]) in tb:
            p.append(f"{w}: doppelt")
        tb.add((r["term"], r["code_prefix"]))
    keys = set()
    defaults: dict[str, int] = {}
    for r in c.portions:
        w = f"portions.csv {r['id']} {r['key']}"
        if not is_food_ref(r["id"]):
            p.append(f"{w}: id ist weder BLS-Code noch eg:<gericht>")
        if r["id"].startswith("eg:") and r["id"] not in dish_ids:
            p.append(f"{w}: Gericht {r['id']} gibt es nicht")
        if not KEY_RE.match(r["key"]):
            p.append(f"{w}: key nur a-z, 0-9 und _")
        if (r["id"], r["key"]) in keys:
            p.append(f"{w}: doppelt")
        keys.add((r["id"], r["key"]))
        qty = _num(r["qty"], w, p, 0.1, 5000)
        if qty is not None and not label_qty_ok(r["label"], qty):
            p.append(f"{w}: Label {r['label']!r} muss mit der Menge enden, z. B. „(… g)“, „(… ml)“ oder „(0,5 l)“, passend zu {r['qty']}")
        if r["default"] not in ("0", "1"):
            p.append(f"{w}: default 0 oder 1")
        elif r["default"] == "1":
            defaults[r["id"]] = defaults.get(r["id"], 0) + 1
        if r["source"] not in SOURCES:
            p.append(f"{w}: Quelle {r['source']!r} nicht in {sorted(SOURCES)}")
    for fid, n in defaults.items():
        if n > 1:
            p.append(f"portions.csv {fid}: {n} Standardportionen (höchstens eine)")
    ud = set()
    for r in c.unit_defaults:
        w = f"unit_defaults.csv {r['code_prefix']}"
        if not PREFIX_RE.match(r["code_prefix"]):
            p.append(f"{w}: kein BLS-Code-Präfix")
        if r["code_prefix"] in ud:
            p.append(f"{w}: doppelt")
        ud.add(r["code_prefix"])
        qty = _num(r["qty"], w, p, 0.1, 5000)
        if qty is not None and not label_qty_ok(r["label"], qty):
            p.append(f"{w}: Label {r['label']!r} muss mit der Menge enden")
        if r["source"] not in SOURCES:
            p.append(f"{w}: Quelle {r['source']!r}")
    for r in c.liquids:
        w = f"liquids.csv {r['pattern']!r}"
        try:
            re.compile(r["pattern"])
        except re.error as e:
            p.append(f"{w}: Regex-Fehler {e}")
        _num(r["density"], w, p, 0.7, 1.5)
    for d in c.dishes:
        if norm(d.name) in names:
            p.append(f"dishes/{d.file}: Name {d.name!r} gleich wie Kurzname von {names[norm(d.name)]}")
        if not label_qty_ok(f"{d.portion_label} ({d.portion_g:g} g)", d.portion_g):
            p.append(f"dishes/{d.file}: Portion {d.portion_label!r} {d.portion_g}")


def check_against_bls(c: Curated, codes_with_energy: set[str], all_codes: set[str]) -> list[str]:
    """Problems that need the BLS data: unknown or excluded codes, prefixes without any code."""
    p: list[str] = []
    for r in c.display_names:
        if r["id"] not in codes_with_energy:
            p.append(f"display_names.csv: {r['id']} nicht im BLS (oder ohne Energie)")
    for name in ("aliases", "portions"):
        for r in getattr(c, name):
            if BLS_CODE_RE.match(r["id"]) and r["id"] not in codes_with_energy:
                p.append(f"{name}.csv: {r['id']} nicht im BLS (oder ohne Energie)")
    for name in ("term_boost", "unit_defaults"):
        for r in getattr(c, name):
            if not any(code.startswith(r["code_prefix"]) for code in all_codes):
                p.append(f"{name}.csv: kein BLS-Code beginnt mit {r['code_prefix']}")
    for d in c.dishes:
        for code, _, _ in d.ingredients:
            if code not in codes_with_energy:
                p.append(f"dishes/{d.file}: Zutat {code} nicht im BLS (oder ohne Energie)")
    return p
