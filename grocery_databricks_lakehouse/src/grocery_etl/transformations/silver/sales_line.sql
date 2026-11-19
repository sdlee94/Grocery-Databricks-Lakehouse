-- POS sales lines: typed, checked and deduplicated. A resent transaction collapses to one row per
-- (transaction_id, line_number). Rows failing a check go to silver.rejects instead.

-- One reject_reason per row: the first failing check wins.
CREATE TEMPORARY VIEW pos_sales_checked AS
SELECT
  s.transaction_id,
  try_cast(s.line_number AS INT) AS line_number,
  s.store_id,
  s.sku,
  try_cast(s.quantity AS INT) AS quantity,
  try_cast(s.unit_price AS DECIMAL(10, 2)) AS unit_price,
  try_cast(s.sold_at AS TIMESTAMP) AS sold_at,
  s.source_file,
  s.load_ts,
  to_json(struct(s.*)) AS raw_record,
  CASE
    WHEN s.transaction_id IS NULL OR try_cast(s.line_number AS INT) IS NULL OR s.store_id IS NULL
      OR s.sku IS NULL OR try_cast(s.sold_at AS TIMESTAMP) IS NULL THEN 'MISSING_KEY'
    WHEN try_cast(s.quantity AS INT) IS NULL OR try_cast(s.unit_price AS DECIMAL(10, 2)) IS NULL THEN 'INVALID_VALUE'
    WHEN p.sku IS NULL THEN 'UNKNOWN_SKU'
  END AS reject_reason
FROM STREAM(${catalog}.bronze.pos_sales_raw) AS s
-- Any version of the SKU counts as known. Checked once per row: a SKU added later
-- does not un-reject earlier rows without a full refresh.
LEFT JOIN (SELECT DISTINCT sku FROM ${catalog}.silver.dim_product) AS p ON s.sku = p.sku;

CREATE TEMPORARY VIEW pos_sales_valid (
  CONSTRAINT passes_checks EXPECT (reject_reason IS NULL) ON VIOLATION DROP ROW,
  CONSTRAINT plausible_quantity EXPECT (quantity BETWEEN 1 AND 50)
) AS SELECT * FROM STREAM(pos_sales_checked);

CREATE OR REFRESH STREAMING TABLE ${catalog}.silver.sales_line
COMMENT 'POS sales lines, typed and deduplicated on transaction_id and line_number.';

CREATE FLOW sales_line_cdc AS AUTO CDC INTO ${catalog}.silver.sales_line
FROM STREAM(pos_sales_valid)
KEYS (transaction_id, line_number)
SEQUENCE BY load_ts
COLUMNS * EXCEPT (raw_record, reject_reason)
STORED AS SCD TYPE 1;

CREATE FLOW pos_sales_rejects AS INSERT INTO ${catalog}.silver.rejects BY NAME
SELECT 'pos_sales_raw' AS source, reject_reason, source_file, load_ts, raw_record, current_timestamp() AS rejected_at
FROM STREAM(pos_sales_checked)
WHERE reject_reason IS NOT NULL;
