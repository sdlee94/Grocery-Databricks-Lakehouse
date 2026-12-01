-- Which stores' POS files have landed for each business date, from the bronze source_file names
-- (pos_<YYYY-MM-DD>_<store_id>.csv). A late file shows as missing until it lands.
-- The expectation records how many store-days are missing; a SQL alert notifies the data team.

CREATE OR REFRESH MATERIALIZED VIEW ${catalog}.gold.store_daily_files (
  business_date DATE COMMENT 'POS business date the file covers',
  store_id STRING COMMENT 'Store code, joins to dim_store',
  file_landed BOOLEAN COMMENT 'True once the store POS file for the date has loaded',
  source_file STRING COMMENT 'Landing file path; NULL while missing',
  loaded_at TIMESTAMP COMMENT 'When the file loaded into bronze',
  CONSTRAINT pos_file_landed EXPECT (file_landed)
)
COMMENT 'One row per store and business date: whether its POS file has landed, and when.'
AS
WITH files AS (
  SELECT
    to_date(substr(element_at(split(source_file, '/'), -1), 5, 10)) AS business_date,
    substr(element_at(split(source_file, '/'), -1), 16, 4) AS store_id,
    source_file,
    min(load_ts) AS loaded_at
  FROM ${catalog}.bronze.pos_sales_raw
  GROUP BY source_file
)
SELECT
  d.date AS business_date,
  s.store_id,
  f.source_file IS NOT NULL AS file_landed,
  f.source_file,
  f.loaded_at
FROM ${catalog}.gold.dim_date AS d
CROSS JOIN ${catalog}.gold.dim_store AS s
LEFT JOIN files AS f ON f.business_date = d.date AND f.store_id = s.store_id
WHERE d.date >= (SELECT min(business_date) FROM files);
