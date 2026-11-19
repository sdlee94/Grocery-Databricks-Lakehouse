-- DC shipment lines: SHIPPED and RECEIVED events merged into one row per (shipment_id, line_number).
-- Sequenced by event order, not load time, so a SHIPPED event that lands after its RECEIVED event
-- is ignored instead of undoing the receipt. Both events carry ship_date, so the merge keeps it.
-- received_date IS NULL means the line is still in transit.
CREATE TEMPORARY VIEW shipments_checked AS
SELECT
  s.shipment_id,
  try_cast(s.line_number AS INT) AS line_number,
  s.store_id,
  s.sku,
  try_cast(s.quantity AS INT) AS quantity,
  s.event_type,
  try_cast(s.event_date AS DATE) AS event_date,
  try_cast(s.ship_date AS DATE) AS ship_date,
  try_cast(s.received_date AS DATE) AS received_date,
  s.source_file,
  s.load_ts,
  to_json(struct(s.*)) AS raw_record,
  CASE
    WHEN s.shipment_id IS NULL OR try_cast(s.line_number AS INT) IS NULL OR s.store_id IS NULL OR s.sku IS NULL
      OR try_cast(s.event_date AS DATE) IS NULL OR try_cast(s.ship_date AS DATE) IS NULL THEN 'MISSING_KEY'
    WHEN try_cast(s.quantity AS INT) IS NULL OR s.event_type NOT IN ('SHIPPED', 'RECEIVED')
      OR (s.event_type = 'RECEIVED' AND try_cast(s.received_date AS DATE) IS NULL) THEN 'INVALID_VALUE'
    WHEN p.sku IS NULL THEN 'UNKNOWN_SKU'
  END AS reject_reason
FROM STREAM(${catalog}.bronze.shipments_raw) AS s
LEFT JOIN (SELECT DISTINCT sku FROM ${catalog}.silver.dim_product) AS p ON s.sku = p.sku;

CREATE TEMPORARY VIEW shipments_valid (
  CONSTRAINT passes_checks EXPECT (reject_reason IS NULL) ON VIOLATION DROP ROW,
  CONSTRAINT plausible_quantity EXPECT (quantity BETWEEN 1 AND 5000)
) AS SELECT * FROM STREAM(shipments_checked);

CREATE OR REFRESH STREAMING TABLE ${catalog}.silver.shipment_line
COMMENT 'DC shipment lines with ship and received dates; received_date IS NULL means in transit.';

CREATE FLOW shipment_line_cdc AS AUTO CDC INTO ${catalog}.silver.shipment_line
FROM STREAM(shipments_valid)
KEYS (shipment_id, line_number)
SEQUENCE BY struct(event_date, CASE event_type WHEN 'SHIPPED' THEN 1 ELSE 2 END)
COLUMNS * EXCEPT (raw_record, reject_reason)
STORED AS SCD TYPE 1;

CREATE FLOW shipments_rejects AS INSERT INTO ${catalog}.silver.rejects BY NAME
SELECT 'shipments_raw' AS source, reject_reason, source_file, load_ts, raw_record, current_timestamp() AS rejected_at
FROM STREAM(shipments_checked)
WHERE reject_reason IS NOT NULL;
