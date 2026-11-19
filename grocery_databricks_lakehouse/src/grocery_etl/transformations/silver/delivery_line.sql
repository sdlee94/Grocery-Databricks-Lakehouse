-- Supplier direct-to-store deliveries (bakery and dairy), typed and checked. Append-only:
-- each delivery line arrives once.
CREATE TEMPORARY VIEW deliveries_checked AS
SELECT
  d.delivery_id,
  d.store_id,
  d.sku,
  try_cast(d.quantity AS INT) AS quantity,
  try_cast(d.delivered_date AS DATE) AS delivered_date,
  d.supplier,
  d.source_file,
  d.load_ts,
  to_json(struct(d.*)) AS raw_record,
  CASE
    WHEN d.delivery_id IS NULL OR d.store_id IS NULL OR d.sku IS NULL
      OR try_cast(d.delivered_date AS DATE) IS NULL THEN 'MISSING_KEY'
    WHEN try_cast(d.quantity AS INT) IS NULL THEN 'INVALID_VALUE'
    WHEN p.sku IS NULL THEN 'UNKNOWN_SKU'
  END AS reject_reason
FROM STREAM(${catalog}.bronze.deliveries_raw) AS d
LEFT JOIN (SELECT DISTINCT sku FROM ${catalog}.silver.dim_product) AS p ON d.sku = p.sku;

CREATE TEMPORARY VIEW deliveries_valid (
  CONSTRAINT passes_checks EXPECT (reject_reason IS NULL) ON VIOLATION DROP ROW,
  CONSTRAINT plausible_quantity EXPECT (quantity BETWEEN 1 AND 5000)
) AS SELECT * FROM STREAM(deliveries_checked);

CREATE OR REFRESH STREAMING TABLE ${catalog}.silver.delivery_line
COMMENT 'Supplier direct-to-store delivery lines, typed. Append-only.'
AS SELECT * EXCEPT (raw_record, reject_reason) FROM STREAM(deliveries_valid);

CREATE FLOW deliveries_rejects AS INSERT INTO ${catalog}.silver.rejects BY NAME
SELECT 'deliveries_raw' AS source, reject_reason, source_file, load_ts, raw_record, current_timestamp() AS rejected_at
FROM STREAM(deliveries_checked)
WHERE reject_reason IS NOT NULL;
