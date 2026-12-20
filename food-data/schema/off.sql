-- off_at pack, schema 1.0 (ODbL 1.0; contents DbCL 1.0). Only Open Food Facts data.
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
-- meta: schema_version '1.0' · pack_id 'off_at' · data_version 'YYYY-MM-DD' · built_at · licence 'ODbL-1.0' · licence_url
--   contents_licence 'DbCL-1.0' · attribution_de · source 'Open Food Facts' · source_url · source_snapshot
--   source_max_last_modified · release_url · pipeline_repo · pipeline_commit · rows · rows_by_tier (JSON)
--   search_rule 'substr-v1' · pack_kind ('release'|'fixture')
CREATE TABLE product (
  gtin INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  brand TEXT,
  quantity TEXT,
  basis INTEGER NOT NULL,
  package_qty REAL,
  serving_qty REAL,
  serving_label TEXT,
  kcal_x10 INTEGER NOT NULL,
  fat_dg INTEGER,
  sat_fat_dg INTEGER,
  carbs_dg INTEGER,
  sugars_dg INTEGER,
  fiber_dg INTEGER,
  protein_dg INTEGER,
  salt_mg INTEGER,
  tier INTEGER NOT NULL,
  q INTEGER NOT NULL,
  pop INTEGER NOT NULL DEFAULT 0,
  grp INTEGER,
  flags INTEGER NOT NULL DEFAULT 0,
  img TEXT,
  last_modified INTEGER,
  search_text TEXT NOT NULL
);
CREATE TABLE product_stub (
  gtin INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  brand TEXT,
  quantity TEXT,
  last_modified INTEGER
);
