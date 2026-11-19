-- Store write-offs (expired and damaged stock), typed and checked. Append-only:
-- one row per store, SKU, date and reason.
CREATE TEMPORARY VIEW write_offs_checked AS
SELECT
  w.store_id,
  w.sku,
  try_cast(w.quantity AS INT) AS quantity,
  w.reason,
  try_cast(w.write_off_date AS DATE) AS write_off_date,
  w.source_file,
  w.load_ts,
  to_json(struct(w.*)) AS raw_record,
  CASE
    WHEN w.store_id IS NULL OR w.sku IS NULL OR try_cast(w.write_off_date AS DATE) IS NULL THEN 'MISSING_KEY'
    WHEN try_cast(w.quantity AS INT) IS NULL OR w.reason NOT IN ('DAMAGE', 'EXPIRY') THEN 'INVALID_VALUE'
    WHEN p.sku IS NULL THEN 'UNKNOWN_SKU'
  END AS reject_reason
FROM STREAM(${catalog}.bronze.write_offs_raw) AS w
LEFT JOIN (SELECT DISTINCT sku FROM ${catalog}.silver.dim_product) AS p ON w.sku = p.sku;

CREATE TEMPORARY VIEW write_offs_valid (
  CONSTRAINT passes_checks EXPECT (reject_reason IS NULL) ON VIOLATION DROP ROW,
  CONSTRAINT plausible_quantity EXPECT (quantity BETWEEN 1 AND 1000)
) AS SELECT * FROM STREAM(write_offs_checked);

CREATE OR REFRESH STREAMING TABLE ${catalog}.silver.write_off
COMMENT 'Store write-offs by reason (DAMAGE, EXPIRY), typed. Append-only.'
AS SELECT * EXCEPT (raw_record, reject_reason) FROM STREAM(write_offs_valid);

CREATE FLOW write_offs_rejects AS INSERT INTO ${catalog}.silver.rejects BY NAME
SELECT 'write_offs_raw' AS source, reject_reason, source_file, load_ts, raw_record, current_timestamp() AS rejected_at
FROM STREAM(write_offs_checked)
WHERE reject_reason IS NOT NULL;
