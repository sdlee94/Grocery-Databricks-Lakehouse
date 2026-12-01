-- Stock alerts: one row per store, SKU, day and alert type, from fct_inventory_daily.
-- Thresholds live in alert_threshold, one row per category, so they can change without new logic.

CREATE OR REFRESH MATERIALIZED VIEW ${catalog}.gold.alert_threshold
COMMENT 'Alert thresholds per category: low and overstock in days of supply, the excess units overstock needs, stale count in days since last count.'
AS SELECT * FROM VALUES
  -- Overstock sits just above the most a normal reorder tops up to: 10 days of demand, capped at
  -- what sells before expiry. Short-life perishables flag sooner. It also needs at least
  -- overstock_min_excess_units beyond that cover: a slow mover holding its 1-3 unit minimum can show
  -- 30+ days of supply without any stock to act on.
  ('Produce', 2, 7, 3, 63),
  ('Dairy', 2, 12, 3, 63),
  ('Bakery', 2, 7, 3, 63),
  ('Meat', 2, 7, 3, 63),
  ('Frozen', 2, 21, 3, 63),
  ('Pantry', 2, 21, 3, 63),
  ('Beverages', 2, 21, 3, 63),
  ('Household', 2, 21, 3, 63)
  AS t(category, low_days_of_supply, overstock_days_of_supply, overstock_min_excess_units, stale_count_days);

CREATE OR REFRESH MATERIALIZED VIEW ${catalog}.gold.fct_stock_alerts
COMMENT 'Stock alerts per store, SKU and day: OUT_OF_STOCK, LOW, OVERSTOCK or STALE_COUNT, with the value that triggered it.'
CLUSTER BY (store_id, inventory_date)
AS
WITH f AS (
  SELECT f.*, t.low_days_of_supply, t.overstock_days_of_supply, t.overstock_min_excess_units, t.stale_count_days
  FROM ${catalog}.gold.fct_inventory_daily AS f
  JOIN ${catalog}.gold.alert_threshold AS t USING (category)
)
SELECT inventory_date, store_id, sku, category, 'OUT_OF_STOCK' AS alert_type,
  CAST(on_hand AS DECIMAL(10, 1)) AS metric_value, CAST(0 AS DECIMAL(10, 1)) AS threshold
FROM f WHERE on_hand <= 0
UNION ALL
SELECT inventory_date, store_id, sku, category, 'LOW', days_of_supply, low_days_of_supply
FROM f WHERE on_hand > 0 AND days_of_supply < low_days_of_supply
UNION ALL
SELECT inventory_date, store_id, sku, category, 'OVERSTOCK', days_of_supply, overstock_days_of_supply
FROM f WHERE days_of_supply > overstock_days_of_supply
  AND on_hand - overstock_days_of_supply * avg_daily_sales_28d >= overstock_min_excess_units
UNION ALL
SELECT inventory_date, store_id, sku, category, 'STALE_COUNT', days_since_count, stale_count_days
FROM f WHERE days_since_count > stale_count_days;
