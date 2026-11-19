-- Cycle counts, typed and checked: the day-0 full count and weekly category counts.
-- Gold uses them as on-hand reset points. Append-only: one row per store, SKU and count date.
CREATE TEMPORARY VIEW cycle_counts_checked AS
SELECT
  try_cast(c.count_date AS DATE) AS count_date,
  c.store_id,
  c.sku,
  try_cast(c.counted_qty AS INT) AS counted_qty,
  c.count_type,
  c.source_file,
  c.load_ts,
  to_json(struct(c.*)) AS raw_record,
  CASE
    WHEN try_cast(c.count_date AS DATE) IS NULL OR c.store_id IS NULL OR c.sku IS NULL THEN 'MISSING_KEY'
    WHEN try_cast(c.counted_qty AS INT) IS NULL OR c.count_type NOT IN ('FULL', 'CYCLE') THEN 'INVALID_VALUE'
    WHEN p.sku IS NULL THEN 'UNKNOWN_SKU'
  END AS reject_reason
FROM STREAM(${catalog}.bronze.cycle_counts_raw) AS c
LEFT JOIN (SELECT DISTINCT sku FROM ${catalog}.silver.dim_product) AS p ON c.sku = p.sku;

CREATE TEMPORARY VIEW cycle_counts_valid (
  CONSTRAINT passes_checks EXPECT (reject_reason IS NULL) ON VIOLATION DROP ROW,
  CONSTRAINT plausible_quantity EXPECT (counted_qty BETWEEN 0 AND 10000)
) AS SELECT * FROM STREAM(cycle_counts_checked);

CREATE OR REFRESH STREAMING TABLE ${catalog}.silver.cycle_count
COMMENT 'Counted on-hand per store, SKU and count date (FULL day-0 count, then weekly CYCLE counts). Append-only.'
AS SELECT * EXCEPT (raw_record, reject_reason) FROM STREAM(cycle_counts_valid);

CREATE FLOW cycle_counts_rejects AS INSERT INTO ${catalog}.silver.rejects BY NAME
SELECT 'cycle_counts_raw' AS source, reject_reason, source_file, load_ts, raw_record, current_timestamp() AS rejected_at
FROM STREAM(cycle_counts_checked)
WHERE reject_reason IS NOT NULL;
