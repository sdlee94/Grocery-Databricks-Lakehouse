-- Access policies for gold (docs/design.md section 7). The apply_governance job runs this before the
-- pipeline, because gold tables reference these functions in their ROW FILTER and MASK clauses.
-- Analyst groups get no grants on the governance schema. Statements are split on semicolons, so
-- none may appear inside a statement.

-- Which stores and categories each persona group may see: one demo group per persona.
-- Production would map one group per store and per merchant category.
CREATE TABLE IF NOT EXISTS ${catalog}.governance.access_map (
  group_name STRING NOT NULL,
  store_id STRING,
  category STRING
)
COMMENT 'Row filter mapping: members of group_name see rows for store_id or for category';

INSERT OVERWRITE ${catalog}.governance.access_map VALUES
  ('store_managers', 'S001', NULL),
  ('merchants', NULL, 'Dairy'),
  ('merchants', NULL, 'Bakery');

-- Groups that work across all stores see every row; other groups see their mapped stores or categories.
-- data_engineers is included so the pipeline, run by an engineer, builds alerts from every row.
CREATE OR REPLACE FUNCTION ${catalog}.governance.store_category_filter(p_store_id STRING, p_category STRING)
RETURNS BOOLEAN
COMMENT 'Row filter for gold facts: all rows for data_engineers, finance and replenishment_analysts, mapped rows for other groups'
RETURN is_account_group_member('data_engineers')
  OR is_account_group_member('finance')
  OR is_account_group_member('replenishment_analysts')
  OR EXISTS (
    SELECT 1 FROM ${catalog}.governance.access_map AS m
    WHERE is_account_group_member(m.group_name)
      AND (m.store_id = p_store_id OR m.category = p_category)
  );

CREATE OR REPLACE FUNCTION ${catalog}.governance.cost_mask(unit_cost DECIMAL(10, 2))
RETURNS DECIMAL(10, 2)
COMMENT 'Column mask: unit cost for finance, NULL for everyone else'
RETURN CASE WHEN is_account_group_member('finance') THEN unit_cost END;

-- Tag cost columns so they can be found, and later governed, by tag. Skipped until the pipeline
-- has created the tables (a new catalog), then applied on the next run.
ALTER STREAMING TABLE ${catalog}.silver.dim_product ALTER COLUMN unit_cost SET TAGS ('sensitivity' = 'cost');
ALTER MATERIALIZED VIEW ${catalog}.gold.dim_product ALTER COLUMN unit_cost SET TAGS ('sensitivity' = 'cost');
ALTER MATERIALIZED VIEW ${catalog}.gold.fct_inventory_daily ALTER COLUMN unit_cost SET TAGS ('sensitivity' = 'cost');
