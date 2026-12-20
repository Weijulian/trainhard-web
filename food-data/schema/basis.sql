-- basis pack, schema 1.0 (CC BY 4.0). No Open Food Facts data.
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
-- meta: schema_version '1.0' · pack_id 'basis' · data_version (semver) · built_at · licence 'CC-BY-4.0' · licence_url
--   attribution_de · source · source_url · release_url · pipeline_repo · pipeline_commit · rows
--   search_rule 'substr-v1' · pack_kind ('release'|'fixture')
CREATE TABLE source (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  version TEXT,
  licence TEXT NOT NULL,
  licence_url TEXT,
  attribution_de TEXT NOT NULL,
  changes_de TEXT
);
CREATE TABLE food (
  rowid INTEGER PRIMARY KEY,
  id TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  name_long TEXT,
  grp TEXT NOT NULL,
  state TEXT,
  basis INTEGER NOT NULL,
  density REAL,
  kcal REAL NOT NULL,
  fat REAL,
  sat_fat REAL,
  carbs REAL,
  sugars REAL,
  fiber REAL,
  protein REAL,
  salt REAL,
  alcohol REAL,
  micro_json TEXT,
  rank INTEGER NOT NULL DEFAULT 0,
  source_id TEXT NOT NULL,
  search_text TEXT NOT NULL
);
CREATE TABLE alias (food_id TEXT NOT NULL, alias TEXT NOT NULL, alias_norm TEXT NOT NULL, region TEXT NOT NULL);
CREATE INDEX alias_norm ON alias(alias_norm);
CREATE TABLE synonym (grp INTEGER NOT NULL, term_norm TEXT NOT NULL, region TEXT, PRIMARY KEY (grp, term_norm)) WITHOUT ROWID;
CREATE INDEX synonym_term ON synonym(term_norm);
CREATE TABLE term_boost (term_norm TEXT NOT NULL, code_prefix TEXT NOT NULL, boost REAL NOT NULL, PRIMARY KEY (term_norm, code_prefix)) WITHOUT ROWID;
CREATE TABLE portion (
  food_id TEXT NOT NULL,
  key TEXT NOT NULL,
  label TEXT NOT NULL,
  qty REAL NOT NULL,
  is_default INTEGER NOT NULL DEFAULT 0,
  source_id TEXT NOT NULL,
  PRIMARY KEY (food_id, key)
) WITHOUT ROWID;
CREATE TABLE unit_default (code_prefix TEXT PRIMARY KEY, label TEXT NOT NULL, qty REAL NOT NULL, source_id TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE dish_component (dish_id TEXT NOT NULL, food_id TEXT NOT NULL, grams REAL NOT NULL, PRIMARY KEY (dish_id, food_id)) WITHOUT ROWID;
