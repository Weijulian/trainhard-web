"""`food-data/shared/golden-search.tsv` (PLAN 5.14 step 9, D3): format, parsing and recall@300.

File format (tab-separated, UTF-8; lines starting with `#` are comments; the first other line is
the header). The columns are a superset of what the pipeline gate 6 (`gates.py parse_golden`) reads:

    qid  split  pack  query  expected  typed  note

- `qid` `g001` … unique, never reused;
- `split` `dev` or `holdout` – fixed once frozen (search tuning in the app uses `dev` only; the
  app's MRR@5 gate runs on `holdout`);
- `pack` the pack of the expected hits: `basis` or `off_at`;
- `query` exactly what the candidate rule substr-v1 receives (gate 6 and this module search it);
- `expected` one or more hits separated by `|`; one of them among the ≤ 300 candidates of its pack
  (highest prior first) counts as found. Forms: `basis:<BLS code>`, `basis:eg:<dish>` (basis
  pack) and `off:<GTIN>` (off_at, digits only);
- `typed` optional: the input as a user types it when it differs from `query` (amount prefix,
  „ohne …“); the app strips these before the rule – used by the app's own ranking tests only;
- `note` free text (why this hit is right; which spelling or synonym is exercised).

The file is frozen: the header carries „# Eingefroren am JJJJ-MM-TT“; later changes only add rows
with new qids (never change query, expected or split of an existing qid).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

COLUMNS = ["qid", "split", "pack", "query", "expected", "typed", "note"]
SPLITS = {"dev", "holdout"}
PACKS = {"basis", "off_at"}
QID_RE = re.compile(r"^g\d{3,4}$")
BASIS_REF_RE = re.compile(r"^basis:(?:[A-Z][0-9A-Z]{6}|eg:[a-z0-9]+(?:-[a-z0-9]+)*)$")
OFF_REF_RE = re.compile(r"^off:\d{8,14}$")
FREEZE_RE = re.compile(r"^#\s*Eingefroren am (\d{4}-\d{2}-\d{2})")
CAP = 300


@dataclass(frozen=True)
class GoldenRow:
    qid: str
    split: str
    pack: str
    query: str
    expected: tuple[str, ...]
    typed: str
    note: str


def parse(path: Path) -> tuple[list[GoldenRow], list[str], str | None]:
    """(rows, problems, freeze date)."""
    problems: list[str] = []
    freeze = None
    rows: list[GoldenRow] = []
    header = None
    seen: set[str] = set()
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if line.startswith("#"):
            m = FREEZE_RE.match(line)
            if m:
                freeze = m.group(1)
            continue
        if not line.strip():
            continue
        cells = line.split("\t")
        if header is None:
            header = cells
            if cells != COLUMNS:
                problems.append(f"Zeile {n}: Kopfzeile {cells!r} statt {COLUMNS!r}")
            continue
        if len(cells) != len(COLUMNS):
            problems.append(f"Zeile {n}: {len(cells)} Spalten statt {len(COLUMNS)}")
            continue
        qid, split, pack, query, expected, typed, note = cells
        if not QID_RE.match(qid) or qid in seen:
            problems.append(f"Zeile {n}: qid {qid!r} ungültig oder doppelt")
        seen.add(qid)
        if split not in SPLITS:
            problems.append(f"Zeile {n}: split {split!r}")
        if pack not in PACKS:
            problems.append(f"Zeile {n}: pack {pack!r}")
        if not query.strip() or query != query.strip():
            problems.append(f"Zeile {n}: query leer oder mit Leerzeichen am Rand")
        refs = tuple(expected.split("|"))
        ref_re = BASIS_REF_RE if pack == "basis" else OFF_REF_RE
        for e in refs:
            if not ref_re.match(e):
                problems.append(f"Zeile {n}: Erwartung {e!r} passt nicht zu pack {pack!r}")
        rows.append(GoldenRow(qid, split, pack, query, refs, typed, note))
    if header is None:
        problems.append("keine Kopfzeile")
    if freeze is None:
        problems.append("Kopf ohne „# Eingefroren am JJJJ-MM-TT“")
    return rows, problems, freeze


def top_by_prior(matches: list[int], prior: list[int], cap: int = CAP) -> list[int]:
    """Indices of the matching rows ordered by prior (desc), then row order; at most `cap` (as the app)."""
    return sorted(matches, key=lambda i: (-prior[i], i))[:cap]


def basis_recall(rows: list[GoldenRow], ids: list[str], texts: list[str], prior: list[int], synonyms, query_variants, matches_query) -> dict:
    """recall@300 of the basis rows, plus the rank by prior of the first expected hit."""
    pos = {fid: i for i, fid in enumerate(ids)}
    results = []
    for r in rows:
        if r.pack != "basis":
            continue
        want = [e[len("basis:"):] for e in r.expected]
        variants = query_variants(r.query, synonyms)
        hits = [i for i, t in enumerate(texts) if matches_query(t, variants)]
        top_ids = [ids[i] for i in top_by_prior(hits, prior)]
        rank = next((k + 1 for k, fid in enumerate(top_ids) if fid in want), None)
        unknown = [w for w in want if w not in pos]
        results.append({"qid": r.qid, "split": r.split, "query": r.query, "found": rank is not None, "rank_by_prior": rank,
                        "candidates": len(hits), "unknown": unknown, "top3": top_ids[:3]})
    n = len(results)
    found = sum(1 for x in results if x["found"])
    return {"queries": n, "found": found, "recall": found / n if n else 0.0, "results": results}
