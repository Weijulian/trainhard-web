-- Selection and projection of the Open Food Facts Parquet export (PLAN 5.5, written from probe P1).
-- One streaming COPY into a small Parquet file: filter and projection happen while reading, the
-- nested lists of the 4.9 M source rows are never materialised. `{src}` and `{dest}` are filled in by
-- build_off_pack.py (quoted paths). DuckDB 2.0 lambda syntax `lambda x: …`.
--
-- Selection: not obsolete · code of 8–14 digits · countries_tags has en:austria or en:germany, or the
-- code has an Austrian GS1 prefix (EAN-13/GTIN-14 90x/91x, EAN-8 90x/91x). P1: AT 23,315 · DE 433,113
-- · AT prefix not tagged AT 32,158 · union 465,203 rows.
-- product_name / generic_name are LIST<STRUCT(lang, text)> with a `main` entry (P1); nutriments is a
-- LIST<STRUCT(name, value, 100g, serving, unit, prepared_value, prepared_100g, prepared_serving,
-- prepared_unit)>; each nut() below is one such struct (or NULL).
CREATE OR REPLACE MACRO nut(nl, n) AS list_extract(list_filter(nl, lambda x: x.name = n), 1);
CREATE OR REPLACE MACRO ltext(l, lc) AS nullif(trim(list_extract(list_filter(l, lambda x: x.lang = lc), 1).text), '');

COPY (
  SELECT
    code,
    ltext(product_name, 'de') AS name_de,
    ltext(product_name, 'main') AS name_main,
    ltext(product_name, 'en') AS name_en,
    list_extract(list_filter(product_name, lambda x: nullif(trim(x.text), '') IS NOT NULL
                                                     AND x.lang NOT IN ('de', 'main', 'en')), 1) AS name_other,
    lang,
    brands,
    quantity,
    product_quantity,
    product_quantity_unit,
    serving_size,
    serving_quantity,
    nutrition_data_per,
    no_nutrition_data,
    schema_version,
    list_has_any(countries_tags, ['en:austria']) AS c_at,
    list_has_any(countries_tags, ['en:germany']) AS c_de,
    stores_tags,
    last_modified_t,
    unique_scans_n,
    scans_n,
    popularity_key,
    completeness,
    list_filter(data_quality_errors_tags, lambda t: t LIKE '%nutrition%' OR t LIKE '%energy%') AS dq_errors,
    list_filter(states_tags, lambda t: t LIKE '%nutrition%') AS st_nutrition,
    list_filter(misc_tags, lambda t: t LIKE '%nutri%') AS misc_nutrition,
    nut(nutriments, 'energy-kcal') AS n_kcal,
    nut(nutriments, 'energy-kj') AS n_kj,
    nut(nutriments, 'energy') AS n_energy,
    nut(nutriments, 'fat') AS n_fat,
    nut(nutriments, 'saturated-fat') AS n_sat_fat,
    nut(nutriments, 'carbohydrates') AS n_carbs,
    nut(nutriments, 'sugars') AS n_sugars,
    nut(nutriments, 'fiber') AS n_fiber,
    nut(nutriments, 'proteins') AS n_protein,
    nut(nutriments, 'salt') AS n_salt,
    nut(nutriments, 'sodium') AS n_sodium,
    nut(nutriments, 'alcohol') AS n_alcohol
  FROM read_parquet({src})
  WHERE NOT coalesce(obsolete, false)
    AND regexp_full_match(code, '[0-9]{8,14}')
    AND ( list_has_any(countries_tags, ['en:austria', 'en:germany'])
          OR regexp_full_match(code, '0?9[01][0-9]{11}')
          OR regexp_full_match(code, '9[01][0-9]{6}') )
) TO {dest} (FORMAT parquet, ROW_GROUP_SIZE 50000);
