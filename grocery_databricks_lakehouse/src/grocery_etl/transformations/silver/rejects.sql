-- Rows that failed a silver check, kept for review instead of silently dropped (docs/design.md section 8).
-- Each source adds an append flow here next to its main flow. source_file traces a reject to its
-- landing file, because Unity Catalog lineage stops at bronze.
CREATE OR REFRESH STREAMING TABLE ${catalog}.silver.rejects (
  source STRING COMMENT 'Bronze table the row came from',
  reject_reason STRING COMMENT 'MISSING_KEY, INVALID_VALUE or UNKNOWN_SKU',
  source_file STRING COMMENT 'Landing file the row was loaded from',
  load_ts TIMESTAMP COMMENT 'When bronze loaded the row',
  raw_record STRING COMMENT 'The bronze row as JSON, values exactly as received',
  rejected_at TIMESTAMP COMMENT 'When silver rejected the row'
)
COMMENT 'Quarantined rows from every silver source, with the reason and the original values.';
