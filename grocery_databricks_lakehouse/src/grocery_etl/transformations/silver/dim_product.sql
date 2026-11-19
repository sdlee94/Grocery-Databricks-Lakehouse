-- Product master with history (SCD type 2). Each extract is a full copy; AUTO CDC compares it with the
-- current version per SKU and opens a new version when category, cost or price changes.
-- Sequenced by extract_date, not load_ts: extracts loaded in one run share a load_ts.
CREATE TEMPORARY VIEW products_typed (
  CONSTRAINT sku_present EXPECT (sku IS NOT NULL) ON VIOLATION DROP ROW
) AS SELECT
  sku,
  product_name,
  category,
  shelf_life_days,
  CAST(unit_cost AS DECIMAL(10, 2)) AS unit_cost,
  CAST(unit_price AS DECIMAL(10, 2)) AS unit_price,
  extract_date
FROM STREAM(${catalog}.bronze.products_raw);

CREATE OR REFRESH STREAMING TABLE ${catalog}.silver.dim_product
COMMENT 'Product master, SCD type 2: one row per SKU version, valid from __START_AT to __END_AT (NULL = current).';

CREATE FLOW dim_product_cdc AS AUTO CDC INTO ${catalog}.silver.dim_product
FROM STREAM(products_typed)
KEYS (sku)
SEQUENCE BY extract_date
COLUMNS * EXCEPT (extract_date)
STORED AS SCD TYPE 2
TRACK HISTORY ON category, unit_cost, unit_price;
