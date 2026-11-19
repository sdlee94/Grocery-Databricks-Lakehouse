-- Store master, current values only (SCD type 1), from the dated store extracts.
CREATE TEMPORARY VIEW stores_typed (
  CONSTRAINT store_id_present EXPECT (store_id IS NOT NULL) ON VIOLATION DROP ROW
) AS SELECT
  store_id,
  store_name,
  banner,
  city,
  province,
  store_size,
  extract_date
FROM STREAM(${catalog}.bronze.stores_raw);

CREATE OR REFRESH STREAMING TABLE ${catalog}.silver.dim_store
COMMENT 'Store master, current values only (SCD type 1).';

CREATE FLOW dim_store_cdc AS AUTO CDC INTO ${catalog}.silver.dim_store
FROM STREAM(stores_typed)
KEYS (store_id)
SEQUENCE BY extract_date
COLUMNS * EXCEPT (extract_date)
STORED AS SCD TYPE 1;
