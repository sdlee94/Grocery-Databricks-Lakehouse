-- Supplier (bakery and dairy) deliveries exactly as received: one CSV per 1-3 day batch. Columns stay as strings.
CREATE OR REFRESH STREAMING TABLE deliveries_raw
COMMENT 'Raw supplier direct-to-store deliveries, append-only. source_file links each row to its landing file.'
AS SELECT
  *,
  _metadata.file_path AS source_file,
  current_timestamp() AS load_ts
FROM STREAM read_files(
  '${landing_path}/deliveries/',
  format => 'csv',
  header => true,
  inferColumnTypes => false,
  pathGlobFilter => '*.csv'
);
