-- Every recorded stock movement as a signed quantity: receipts +, sales and write-offs -.
-- A materialized view, not a streaming table: sales_line and shipment_line are AUTO CDC targets
-- that update rows, and a streaming read needs append-only input.
-- Day-0 count + net movements up to a count date = counted quantity, unless an anomaly hid a sale.
CREATE OR REFRESH MATERIALIZED VIEW ${catalog}.silver.inventory_movement
COMMENT 'Stock movements per store and SKU: SALE, DC_RECEIPT, SUPPLIER_DELIVERY, WRITE_OFF_DAMAGE, WRITE_OFF_EXPIRY.'
AS
SELECT to_date(sold_at) AS movement_date, store_id, sku, 'SALE' AS movement_type,
  -quantity AS quantity, transaction_id AS reference_id
FROM ${catalog}.silver.sales_line
UNION ALL
SELECT received_date, store_id, sku, 'DC_RECEIPT', quantity, shipment_id
FROM ${catalog}.silver.shipment_line
WHERE received_date IS NOT NULL
UNION ALL
SELECT delivered_date, store_id, sku, 'SUPPLIER_DELIVERY', quantity, delivery_id
FROM ${catalog}.silver.delivery_line
UNION ALL
SELECT write_off_date, store_id, sku, concat('WRITE_OFF_', reason), -quantity, NULL
FROM ${catalog}.silver.write_off;
