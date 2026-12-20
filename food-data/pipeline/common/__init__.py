"""Shared, pure building blocks of the food-data pipeline (PLAN 5.3 `pipeline/common/`).

normalize.py  norm() and text helpers (contract: app `src/lib/nutrition/norm.ts`)
gtin.py       barcode normalisation and classes (contract: app `src/lib/nutrition/gtin.ts`)
search.py     search rule substr-v1 and `search_text` (contract: app `src/lib/nutrition/substr.ts`)
nutrients.py  nutrient reader for the Open Food Facts Parquet export (PLAN 5.6 reader A)
quality.py    plausibility rules, flags and the quality score q (PLAN 5.6)

The scripts run with `python -I`, so they put `food-data/pipeline` on `sys.path` themselves and
import these modules as `common.<module>`.
"""
