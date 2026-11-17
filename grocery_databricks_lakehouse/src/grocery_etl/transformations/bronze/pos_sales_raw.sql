-- POS sales lines exactly as received: one CSV per store per day.
-- Columns stay as strings; silver applies types and deduplication.
-- pathGlobFilter skips the generator's in-progress _*.tmp files.
CREATE OR REFRESH STREAMING TABLE pos_sales_raw
COMMENT 'Raw POS sales lines, append-only. source_file links each row to its landing file.'
AS SELECT
  *,
  _metadata.file_path AS source_file,
  current_timestamp() AS load_ts
FROM STREAM read_files(
  '${landing_path}/pos/',
  format => 'csv',
  header => true,
  inferColumnTypes => false,
  pathGlobFilter => '*.csv'
);
