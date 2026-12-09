# Grocery Inventory Lakehouse On Databricks

An end-to-end inventory lakehouse on Databricks Free Edition for a fictional grocery chain called Northfield. It runs 25 stores and 2,000 SKUs over a year of synthetic data. Every night it turns point-of-sale, shipment, delivery, write-off and stock-count files into a daily on-hand position for each store and SKU, then flags out-of-stocks, low stock, overstock and stale counts. Row filters and column masks decide who sees which rows and costs. Results reach users through dashboards, a Genie space for plain-English questions, and a missing-file alert. The whole build is deployed from Git with Declarative Automation Bundles.

## What it demonstrates

- **Ingestion:** Auto Loader picks up only new files from a Unity Catalog volume, and bronze keeps every row as received, plus the source file and load time.
- **Declarative pipelines:** one Lakeflow pipeline in SQL takes the data from bronze through silver to gold:
  - AUTO CDC for deduplication, out-of-order events and SCD type 2 product history
  - quality expectations, with failing rows quarantined in a rejects table that keeps their raw values
- **Inventory logic:** on-hand is the last cycle count plus the net movements since. The gap found at each count is the shrink signal. Days of supply uses the last 28 days of sales, and alert thresholds are stored as data per category.
- **Governance:** groups, least-privilege grants declared in the bundle, a row filter by store and category, a cost mask that only finance can see past, and cost-sensitivity tags.
- **Consumption:**
  - AI/BI dashboards that run with the viewer's credentials, so the filters apply
  - a Genie space with instructions and example SQL
  - a SQL alert for missing store files
- **Operations:** a nightly job, dev and prod catalogs from one bundle, and GitHub Actions running tests and validation, then deploying to dev on merge.

## Architecture

```mermaid
flowchart LR
    GEN["generate_data job<br/>day-by-day stock simulation"] --> LAND["Landing volume<br/>CSV and Parquet files"]
    LAND --> BRZ["Bronze<br/>raw, append-only"]
    BRZ --> SLV["Silver<br/>typed, deduplicated,<br/>movement ledger, rejects"]
    SLV --> GLD["Gold<br/>fct_inventory_daily,<br/>fct_stock_alerts, dims"]
    GOV["apply_governance job<br/>row filter, cost mask, tags"] -.-> GLD
    GLD --> DASH["Dashboards"]
    GLD --> GENIE["Genie space"]
    GLD --> ALERT["Missing-file alert"]
```

The `nightly` job runs at 05:00 Mountain. It lands every day up to yesterday (normally just one) and reapplies governance, then refreshes the pipeline, so gold is fresh by 06:00.

**Prod at a glance** (first full build, 2026-12-01):

| | |
|---|---|
| History | 377 days, 2025-11-19 to 2026-11-30 |
| POS lines | 14.9M |
| Daily inventory rows | 18.9M |
| First pipeline build | 7 minutes |
| Rows quarantined | 10 |
| Fill rate (units sold ÷ units customers tried to buy) | 96% |

## Screenshots

**Inventory health dashboard**

![Inventory health dashboard](docs/images/inventory-health-dashboard.png)

**Genie: a plain-English question, its generated SQL and the answer**

![Genie answer](docs/images/genie-answer.png)

**Governance: the same query as a store manager and as finance.** The row filter limits the store manager to store S001, and `unit_cost` is masked for everyone outside finance.

![Row filter and cost mask](docs/images/row-filter-cost-mask.png)

## Design

[docs/design.md](docs/design.md) is the full design document: personas and requirements, source data and seeded anomalies, the data model and inventory logic, governance, data quality, orchestration, and a table of key decisions and trade-offs with what I'd change in production.

## Repository layout

```
grocery_databricks_lakehouse/      the bundle
  databricks.yml                   targets (dev, prod) and variables
  resources/                       pipeline, jobs, dashboards, Genie space, alert, catalog and schemas
  src/generator/                   synthetic data generator (Python wheel)
  src/grocery_etl/transformations/ pipeline SQL: bronze/, silver/, gold/
  src/governance/                  policies.sql and the job that applies it
  src/dashboards/                  dashboard definitions (.lvdash.json)
  tests/                           pytest for the generator and governance SQL
.github/workflows/bundle.yml       CI: lint, test and validate on PRs, deploy to dev on merge
docs/design.md                     design document
```

## Testing

- **Generator (pytest, in CI):** reproducibility, file-for-file equality between one long run and resumed nightly batches, every seeded anomaly appearing where expected, realism bounds such as fill rate, and the stock identity: day-0 count + receipts − sales − write-offs = counted stock.
- **Governance (pytest, in CI):** `policies.sql` splits into the statements the job runs, with the catalog substituted.
- **Pipeline (expectations, every run):** silver checks quarantine bad rows to `silver.rejects`. In gold, `count_reconciles` uses the fact that the simulation has no theft: every cycle count should match the recorded movements, so it checks sales, receipts, write-offs, deduplication and shipment ordering end to end. Expected violations are only the injected anomalies and days still waiting on late files. Pass rates show on the Data health dashboard.
- **Not covered yet:** pipeline SQL isn't unit-tested on small hand-built inputs. Next would be a Databricks Connect test for edge cases real data rarely hits, such as a product category change between two counts or a renamed landing file.

## Running it yourself

**Prerequisites:**
- A Databricks workspace; Free Edition works
- The Databricks CLI, authenticated to that workspace
- `uv`
- Account groups named `data_engineers`, `store_managers`, `merchants`, `replenishment_analysts` and `finance`, with you in `data_engineers`

Run the tests locally:

```bash
cd grocery_databricks_lakehouse
uv sync --dev
uv run pytest
```

**First deploy to a target.** Run this once per target; the example uses prod. Free Edition can't create catalogs through the API, and a few objects depend on others existing first:

1. Create the catalog `grocery_prod` in the UI with Default Storage, then hand it to the bundle:
   ```bash
   databricks bundle deployment bind grocery grocery_prod -t prod
   ```
2. Run the first deploy. Everything deploys except the Genie space, which needs the gold tables to exist.
   ```bash
   databricks bundle deploy -t prod
   ```
3. Create the row-filter and mask functions that gold refers to:
   ```bash
   databricks bundle run apply_governance -t prod
   ```
4. Land the backfill, one day per `days`, starting 2025-11-19. This must come before the first pipeline run, because Auto Loader can't infer a schema from an empty folder.
   ```bash
   databricks bundle run generate_data -t prod --params days=377
   ```
5. Run the first full pipeline build:
   ```bash
   databricks bundle run grocery_etl -t prod
   ```
6. Deploy again. This creates the Genie space.
   ```bash
   databricks bundle deploy -t prod
   ```
7. Apply the cost tags that were skipped in step 3:
   ```bash
   databricks bundle run apply_governance -t prod
   ```

After that the nightly job keeps the target current. Each run lands every day up to yesterday, so a missed night is filled in by the next run, and the missing-file alert flags the gap the morning it happens.

In dev, merging to `main` deploys automatically through GitHub Actions. Dev schedules are paused, and dev objects carry a "(dev)" suffix.

## Notes

- All data is synthetic, from a seeded day-by-day stock simulation. Each run saves the simulation's state in the landing volume (`_state/`) and the next run resumes from it, so a nightly batch takes seconds however long the history. Deleting `_state/` makes the next run replay from the start date once.
- The deploying identity must be in `data_engineers`. The alerts table is built from the row-filtered fact, so a runner with partial visibility would build alerts from only its own rows.

## How I built it

I designed the system and made the architecture and modelling decisions, then built it with Claude Code as a coding assistant, reviewing every change. The commits it contributed to carry a `Co-Authored-By: Claude` trailer.

## License

[MIT](LICENSE)
