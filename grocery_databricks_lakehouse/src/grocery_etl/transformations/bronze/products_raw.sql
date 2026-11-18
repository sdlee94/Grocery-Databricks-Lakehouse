-- Product master extracts as received. Parquet carries its own types (unit_cost is DECIMAL(10,2)).
-- Each new extract file appends; silver builds the SCD type 2 dimension from them.
CREATE OR REFRESH STREAMING TABLE products_raw
COMMENT 'Raw product master extracts, append-only. source_file links each row to its landing file.'
AS SELECT
  *,
  _metadata.file_path AS source_file,
  current_timestamp() AS load_ts
FROM STREAM read_files(
  '${landing_path}/products/',
  format => 'parquet',
  pathGlobFilter => '*.parquet'
);
