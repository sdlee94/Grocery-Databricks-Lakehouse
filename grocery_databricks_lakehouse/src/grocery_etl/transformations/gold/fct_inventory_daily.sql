-- Daily inventory per store, SKU and day, from the day-0 count to the latest POS date.
--
-- On-hand (end of day) = quantity at the last count + net movements since that count, so each
-- cycle count trues up the books. On a count day, count_variance = counted - the on-hand expected
-- from the previous count: the shrink signal. Counts and on-hand are both at close.
-- In-transit = DC units shipped but not yet received. Days of supply = on-hand / average daily
-- sales over the last 28 days (fewer at the start of the history). Category, cost and price are
-- the product version valid that day.

-- Columns are declared so the cost mask and the store/category row filter can be attached
-- (governance schema, applied by the apply_governance job). Declared types must match the query exactly.
CREATE OR REFRESH MATERIALIZED VIEW ${catalog}.gold.fct_inventory_daily (
  inventory_date DATE COMMENT 'Business day; quantities are end-of-day positions',
  store_id STRING COMMENT 'Store code, joins to dim_store',
  sku STRING COMMENT 'Product code, joins to dim_product',
  category STRING COMMENT 'Product category on that day',
  on_hand BIGINT COMMENT 'Units on hand at close: quantity at the last count plus net movements since',
  in_transit BIGINT COMMENT 'Units shipped from the DC but not yet received',
  sold_qty BIGINT COMMENT 'Units sold that day',
  received_qty BIGINT COMMENT 'Units received from the DC and suppliers that day',
  expired_qty BIGINT COMMENT 'Units written off as expired that day',
  damaged_qty BIGINT COMMENT 'Units written off as damaged that day',
  counted_qty INT COMMENT 'Units counted that day; NULL when the SKU was not counted',
  count_variance BIGINT COMMENT 'On count days: counted minus the on-hand expected from the previous count. Negative = unexplained loss',
  last_count_date DATE COMMENT 'Most recent stock count up to this day',
  days_since_count INT COMMENT 'Days since last_count_date',
  avg_daily_sales_28d DECIMAL(10, 2) COMMENT 'Average units sold per day over the last 28 days',
  days_of_supply DECIMAL(10, 1) COMMENT 'on_hand / avg_daily_sales_28d; NULL when nothing sold',
  unit_cost DECIMAL(10, 2) COMMENT 'Supplier cost per unit on that day; visible to finance only' MASK ${catalog}.governance.cost_mask,
  unit_price DECIMAL(10, 2) COMMENT 'Shelf price per unit on that day',
  -- Warn only: negative on-hand means receipts not yet landed or unrecorded sales, for review.
  CONSTRAINT on_hand_not_negative EXPECT (on_hand >= 0),
  -- Warn only. The generator has no theft, so every count should match the recorded movements:
  -- this end-to-end check covers sales, receipts, write-offs, dedup and shipment sequencing. Expected
  -- violations: injected anomalies (unknown SKU, missing POS file) and recent days whose late files
  -- or deliveries batch haven't landed yet.
  CONSTRAINT count_reconciles EXPECT (count_variance IS NULL OR count_variance = 0),
  CONSTRAINT on_hand_equals_count_on_count_days EXPECT (counted_qty IS NULL OR on_hand = counted_qty),
  CONSTRAINT in_transit_not_negative EXPECT (in_transit >= 0)
)
WITH ROW FILTER ${catalog}.governance.store_category_filter ON (store_id, category)
COMMENT 'Inventory per store, SKU and day: on-hand, in-transit, movements, count variance and days of supply.'
CLUSTER BY (store_id, inventory_date)
AS
WITH movements AS (
  SELECT
    store_id,
    sku,
    movement_date AS inventory_date,
    sum(CASE WHEN movement_type = 'SALE' THEN -quantity ELSE 0 END) AS sold_qty,
    sum(CASE WHEN movement_type IN ('DC_RECEIPT', 'SUPPLIER_DELIVERY') THEN quantity ELSE 0 END) AS received_qty,
    sum(CASE WHEN movement_type = 'WRITE_OFF_EXPIRY' THEN -quantity ELSE 0 END) AS expired_qty,
    sum(CASE WHEN movement_type = 'WRITE_OFF_DAMAGE' THEN -quantity ELSE 0 END) AS damaged_qty,
    sum(quantity) AS net_qty
  FROM ${catalog}.silver.inventory_movement
  GROUP BY ALL
),

-- + on the day a line ships, - on the day it is received; the running total is in-transit stock.
transit AS (
  SELECT store_id, sku, inventory_date, sum(quantity) AS in_transit_change
  FROM (
    SELECT store_id, sku, ship_date AS inventory_date, quantity FROM ${catalog}.silver.shipment_line
    UNION ALL
    SELECT store_id, sku, received_date, -quantity FROM ${catalog}.silver.shipment_line
    WHERE received_date IS NOT NULL
  )
  GROUP BY ALL
),

daily AS (
  SELECT
    s.store_id,
    p.sku,
    d.date AS inventory_date,
    coalesce(m.sold_qty, 0) AS sold_qty,
    coalesce(m.received_qty, 0) AS received_qty,
    coalesce(m.expired_qty, 0) AS expired_qty,
    coalesce(m.damaged_qty, 0) AS damaged_qty,
    coalesce(m.net_qty, 0) AS net_qty,
    coalesce(t.in_transit_change, 0) AS in_transit_change,
    c.counted_qty
  FROM ${catalog}.gold.dim_store AS s
  CROSS JOIN (SELECT DISTINCT sku FROM ${catalog}.silver.dim_product) AS p
  CROSS JOIN ${catalog}.gold.dim_date AS d
  LEFT JOIN movements AS m
    ON m.store_id = s.store_id AND m.sku = p.sku AND m.inventory_date = d.date
  LEFT JOIN transit AS t
    ON t.store_id = s.store_id AND t.sku = p.sku AND t.inventory_date = d.date
  LEFT JOIN ${catalog}.silver.cycle_count AS c
    ON c.store_id = s.store_id AND c.sku = p.sku AND c.count_date = d.date
),

running AS (
  SELECT
    *,
    sum(net_qty) OVER so_far AS cum_net,
    sum(in_transit_change) OVER so_far AS in_transit,
    max(CASE WHEN counted_qty IS NOT NULL THEN inventory_date END) OVER so_far AS last_count_date,
    avg(sold_qty) OVER last_28_days AS avg_daily_sales_28d
  FROM daily
  WINDOW
    so_far AS (PARTITION BY store_id, sku ORDER BY inventory_date ROWS UNBOUNDED PRECEDING),
    last_28_days AS (PARTITION BY store_id, sku ORDER BY inventory_date ROWS BETWEEN 27 PRECEDING AND CURRENT ROW)
),

-- The count each day's on-hand starts from (latest count up to today) and the one before it
-- (latest count before today), each with the running net movement on its count day.
segments AS (
  SELECT
    *,
    last_value(counted_qty, true) OVER so_far AS base_qty,
    last_value(CASE WHEN counted_qty IS NOT NULL THEN cum_net END, true) OVER so_far AS base_cum_net,
    last_value(counted_qty, true) OVER before_today AS prev_base_qty,
    last_value(CASE WHEN counted_qty IS NOT NULL THEN cum_net END, true) OVER before_today AS prev_base_cum_net
  FROM running
  WINDOW
    so_far AS (PARTITION BY store_id, sku ORDER BY inventory_date ROWS UNBOUNDED PRECEDING),
    before_today AS (PARTITION BY store_id, sku ORDER BY inventory_date ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING)
)

SELECT
  f.inventory_date,
  f.store_id,
  f.sku,
  p.category,
  f.base_qty + f.cum_net - f.base_cum_net AS on_hand,
  f.in_transit,
  f.sold_qty,
  f.received_qty,
  f.expired_qty,
  f.damaged_qty,
  f.counted_qty,
  CASE WHEN f.counted_qty IS NOT NULL AND f.prev_base_qty IS NOT NULL
    THEN f.counted_qty - (f.prev_base_qty + f.cum_net - f.prev_base_cum_net) END AS count_variance,
  f.last_count_date,
  datediff(f.inventory_date, f.last_count_date) AS days_since_count,
  CAST(f.avg_daily_sales_28d AS DECIMAL(10, 2)) AS avg_daily_sales_28d,
  CAST((f.base_qty + f.cum_net - f.base_cum_net) / nullif(f.avg_daily_sales_28d, 0) AS DECIMAL(10, 1)) AS days_of_supply,
  p.unit_cost,
  p.unit_price
FROM segments AS f
JOIN ${catalog}.silver.dim_product AS p
  ON p.sku = f.sku
  AND f.inventory_date >= p.__START_AT
  AND (p.__END_AT IS NULL OR f.inventory_date < p.__END_AT);
