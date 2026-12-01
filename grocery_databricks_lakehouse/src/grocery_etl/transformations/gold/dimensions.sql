-- Star-schema dimensions for BI and Genie: current store and product attributes, and a date
-- dimension covering the inventory history (day-0 count to the latest POS date).
-- is_complete marks days every source has landed for. Supplier deliveries arrive in 1-3 day batches,
-- so the latest POS day often lacks its Bakery and Dairy receipts; reports use the latest complete day.

CREATE OR REFRESH MATERIALIZED VIEW ${catalog}.gold.dim_date (
  date DATE COMMENT 'Calendar day; joins to inventory_date and business_date',
  year INT COMMENT 'Calendar year',
  quarter INT COMMENT 'Calendar quarter, 1 to 4',
  month INT COMMENT 'Month number, 1 to 12',
  month_name STRING COMMENT 'Month name, e.g. December',
  week_of_year INT COMMENT 'ISO week number',
  day_name STRING COMMENT 'Day of the week, e.g. Monday',
  is_weekend BOOLEAN COMMENT 'True on Saturday and Sunday',
  is_complete BOOLEAN COMMENT 'True when every source has landed for the day. The latest complete day is what reports call today'
)
COMMENT 'One row per day from the day-0 stock count to the latest POS sales date.'
AS SELECT
  date,
  year(date) AS year,
  quarter(date) AS quarter,
  month(date) AS month,
  date_format(date, 'MMMM') AS month_name,
  weekofyear(date) AS week_of_year,
  date_format(date, 'EEEE') AS day_name,
  dayofweek(date) IN (1, 7) AS is_weekend,
  -- Deliveries files are named deliveries_<first day>_<last day>.csv; the last day landed bounds completeness.
  date <= (
    SELECT max(to_date(element_at(split(replace(element_at(split(source_file, '/'), -1), '.csv', ''), '_'), -1)))
    FROM ${catalog}.bronze.deliveries_raw
  ) AS is_complete
FROM (
  SELECT explode(sequence(
    (SELECT min(count_date) FROM ${catalog}.silver.cycle_count WHERE count_type = 'FULL'),
    (SELECT max(to_date(sold_at)) FROM ${catalog}.silver.sales_line)
  )) AS date
);

CREATE OR REFRESH MATERIALIZED VIEW ${catalog}.gold.dim_store (
  store_id STRING COMMENT 'Store code, S001 to S025',
  store_name STRING COMMENT 'Banner, city and store number',
  banner STRING COMMENT 'Store format: Northfield Market, Express or Fresh',
  city STRING COMMENT 'City',
  province STRING COMMENT 'Province code: BC, AB, SK or MB',
  store_size STRING COMMENT 'small, medium or large, by daily transactions'
)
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
