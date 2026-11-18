-- DC shipment events exactly as received: one CSV per day. Columns stay as strings;
-- silver merges SHIPPED and RECEIVED into one row per shipment line.
CREATE OR REFRESH STREAMING TABLE shipments_raw
COMMENT 'Raw DC shipment events (SHIPPED and RECEIVED), append-only. source_file links each row to its landing file.'
AS SELECT
  *,
  _metadata.file_path AS source_file,
  current_timestamp() AS load_ts
FROM STREAM read_files(
  '${landing_path}/shipments/',
  format => 'csv',
  header => true,
  inferColumnTypes => false,
  pathGlobFilter => '*.csv'
);
