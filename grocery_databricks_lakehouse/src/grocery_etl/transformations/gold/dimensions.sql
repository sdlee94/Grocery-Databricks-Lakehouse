-- Star-schema dimensions for BI and Genie: current store and product attributes, and a date
-- dimension covering the inventory history (day-0 count to the latest POS date).

CREATE OR REFRESH MATERIALIZED VIEW ${catalog}.gold.dim_date
COMMENT 'One row per day from the day-0 stock count to the latest POS sales date.'
AS SELECT
  date,
  year(date) AS year,
  quarter(date) AS quarter,
  month(date) AS month,
  date_format(date, 'MMMM') AS month_name,
  weekofyear(date) AS week_of_year,
  date_format(date, 'EEEE') AS day_name,
  dayofweek(date) IN (1, 7) AS is_weekend
FROM (
  SELECT explode(sequence(
    (SELECT min(count_date) FROM ${catalog}.silver.cycle_count WHERE count_type = 'FULL'),
    (SELECT max(to_date(sold_at)) FROM ${catalog}.silver.sales_line)
  )) AS date
);

CREATE OR REFRESH MATERIALIZED VIEW ${catalog}.gold.dim_store
COMMENT 'Stores with their banner, location and size.'
AS SELECT store_id, store_name, banner, city, province, store_size
FROM ${catalog}.silver.dim_store;

CREATE OR REFRESH MATERIALIZED VIEW ${catalog}.gold.dim_product (
  sku STRING COMMENT 'Product code',
  product_name STRING COMMENT 'Brand, item and size',
  category STRING COMMENT 'Current product category',
  shelf_life_days INT COMMENT 'Days a unit can be sold after receipt',
  unit_cost DECIMAL(10, 2) COMMENT 'Current supplier cost per unit; visible to finance only' MASK ${catalog}.governance.cost_mask,
  unit_price DECIMAL(10, 2) COMMENT 'Current shelf price per unit'
)
COMMENT 'Products with their current category, shelf life, cost and price. Facts carry the values valid on each day.'
AS SELECT sku, product_name, category, shelf_life_days, unit_cost, unit_price
FROM ${catalog}.silver.dim_product
WHERE __END_AT IS NULL;
