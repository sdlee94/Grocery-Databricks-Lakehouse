-- Stock alerts: one row per store, SKU, day and alert type, from fct_inventory_daily.
-- Thresholds live in alert_threshold, one row per category, so they can change without new logic.

CREATE OR REFRESH MATERIALIZED VIEW ${catalog}.gold.alert_threshold (
  category STRING COMMENT 'Product category the thresholds apply to',
  low_days_of_supply INT COMMENT 'LOW alert when days of supply is below this',
  overstock_days_of_supply INT COMMENT 'OVERSTOCK alert when days of supply is above this and the excess rule holds',
  overstock_min_excess_units INT COMMENT 'OVERSTOCK also needs on-hand to exceed that many days of sales by at least this many units',
  stale_count_days INT COMMENT 'STALE_COUNT alert when days since the last count is above this'
)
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

CREATE OR REFRESH MATERIALIZED VIEW ${catalog}.gold.fct_stock_alerts (
  inventory_date DATE COMMENT 'Business day the alert applies to',
  store_id STRING COMMENT 'Store code, joins to dim_store',
  sku STRING COMMENT 'Product code, joins to dim_product',
  category STRING COMMENT 'Product category on that day',
  alert_type STRING COMMENT 'OUT_OF_STOCK (on-hand <= 0), LOW (days of supply below threshold), OVERSTOCK (days of supply and excess units above threshold) or STALE_COUNT (not counted for too long)',
  metric_value DECIMAL(10, 1) COMMENT 'Value that triggered the alert: on-hand units, days of supply or days since count',
  threshold DECIMAL(10, 1) COMMENT 'Threshold it crossed, from alert_threshold'
)
WITH ROW FILTER ${catalog}.governance.store_category_filter ON (store_id, category)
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
SELECT inventory_date, store_id, sku, category, 'LOW', days_of_supply, CAST(low_days_of_supply AS DECIMAL(10, 1))
FROM f WHERE on_hand > 0 AND days_of_supply < low_days_of_supply
UNION ALL
SELECT inventory_date, store_id, sku, category, 'OVERSTOCK', days_of_supply, CAST(overstock_days_of_supply AS DECIMAL(10, 1))
FROM f WHERE days_of_supply > overstock_days_of_supply
  AND on_hand - overstock_days_of_supply * avg_daily_sales_28d >= overstock_min_excess_units
UNION ALL
SELECT inventory_date, store_id, sku, category, 'STALE_COUNT', CAST(days_since_count AS DECIMAL(10, 1)), CAST(stale_count_days AS DECIMAL(10, 1))
FROM f WHERE days_since_count > stale_count_days;
