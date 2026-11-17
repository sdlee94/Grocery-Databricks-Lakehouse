-- Store master snapshots as received (Parquet).
CREATE OR REFRESH STREAMING TABLE stores_raw
COMMENT 'Raw store master snapshots, append-only. source_file links each row to its landing file.'
AS SELECT
  *,
  _metadata.file_path AS source_file,
  current_timestamp() AS load_ts
FROM STREAM read_files(
  '${landing_path}/stores/',
  format => 'parquet',
  pathGlobFilter => '*.parquet'
);
