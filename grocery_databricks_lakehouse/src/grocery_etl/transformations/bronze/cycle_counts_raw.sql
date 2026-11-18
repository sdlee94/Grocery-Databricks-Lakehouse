-- Cycle counts exactly as received: the day-0 full count, then weekly rotating-category counts. Columns stay as strings.
CREATE OR REFRESH STREAMING TABLE cycle_counts_raw
COMMENT 'Raw store x SKU cycle counts, append-only. source_file links each row to its landing file.'
AS SELECT
  *,
  _metadata.file_path AS source_file,
  current_timestamp() AS load_ts
FROM STREAM read_files(
  '${landing_path}/cycle_counts/',
  format => 'csv',
  header => true,
  inferColumnTypes => false,
  pathGlobFilter => '*.csv'
);
