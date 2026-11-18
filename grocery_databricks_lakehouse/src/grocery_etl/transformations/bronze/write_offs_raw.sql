-- Write-offs exactly as received: one CSV per store per day, header-only on days with none. Columns stay as strings.
CREATE OR REFRESH STREAMING TABLE write_offs_raw
COMMENT 'Raw store write-offs (DAMAGE, EXPIRY), append-only. source_file links each row to its landing file.'
AS SELECT
  *,
  _metadata.file_path AS source_file,
  current_timestamp() AS load_ts
FROM STREAM read_files(
  '${landing_path}/write_offs/',
  format => 'csv',
  header => true,
  inferColumnTypes => false,
  pathGlobFilter => '*.csv'
);
