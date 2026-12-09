# Grocery Store Inventory Lakehouse — Design Document

A grocery store inventory lakehouse on Databricks Free Edition for a fictional Western Canadian chain, Northfield Grocers. Sections 4–12 describe the system as built and deployed to dev and prod (as of 2026-12-01).

## 1. Overview

**Problem.** Store inventory data arrives from point-of-sale, distribution centre shipments, supplier deliveries and periodic store counts, each on its own schedule and in its own format. Teams reconcile it by hand, so out-of-stocks and overstock are spotted days late.

**Aim.** Flag likely out-of-stocks and overstock early enough for store managers and merchants to act the same day. One governed lakehouse gives a trusted, daily view of on-hand inventory by store and SKU, with data quality checks and role-based access.

**In scope**

- Batch ingestion of 4–5 sources for ~25 stores and ~2,000 SKUs over one year (~18M store × SKU × day rows; synthetic data)
- Bronze, silver and gold layers with quality expectations
- Unity Catalog governance, a dashboard and a natural-language query space
- Deployable from Git with Asset Bundles

**Out of scope:** real-time streaming from store systems, production SLAs, write-back to source systems.

## 2. Stakeholders and personas

| Persona | Decision they make | What they need from the build | Access level |
| --- | --- | --- | --- |
| Store manager | What to reorder or mark down today | Store-level stock, out-of-stock alerts | Own store only |
| Category merchant | Which SKUs are over- or under-stocked across stores | Days of supply, sell-through by category | All stores, own categories |
| Replenishment analyst | Order quantities to the distribution centre | Demand history, in-transit stock | All stores |
| Finance / loss prevention | Where shrink is happening | Count variances, write-offs | All stores, cost columns |
| Data platform team | How the platform runs and what it costs | Pipeline health, lineage, cost by job | Admin |

## 3. Requirements

**Functional**

1. Ingest each new source file automatically, without reprocessing files already loaded.
2. Produce a daily on-hand inventory snapshot per store and SKU.
3. Flag likely out-of-stocks and overstock using days of supply.
4. Let a merchant ask inventory questions in plain English.
5. Show lineage from any gold metric back to its source file (Unity Catalog lineage to bronze, then the bronze `source_file` column).

**Non-functional**

| Area | Target |
| --- | --- |
| Freshness | Gold tables updated by 06:00 Mountain daily |
| Data quality | Records failing critical checks quarantined, not dropped silently |
| Security | Store managers see only their store; cost columns masked for non-finance roles |
| Auditability | Every table change traceable via Delta history and Unity Catalog lineage |
| Cost | Serverless or auto-terminating compute; all jobs tagged by use case |
| Recoverability | Any gold table restorable to a prior version via time travel |

## 4. Source data inventory

| Source | Real-world system | Format | Arrival | Grain | Notes |
| --- | --- | --- | --- | --- | --- |
| POS sales | Store point-of-sale | CSV | Daily per store | Transaction line | Largest volume. Sales are capped by stock, so stock-outs lose sales |
| DC shipments to stores | Warehouse management system | CSV, one event file per day | Daily | Shipment line event | `SHIPPED` and `RECEIVED` events; both carry `ship_date`, `RECEIVED` adds `received_date`. Stock counts as on-hand only once received, in transit until then |
| Direct store deliveries | Supplier EDI / portal | CSV, one file per 1–3 day batch | Ad hoc | Delivery line | Bakery and dairy only. Mirrors the irregular batch-upload pattern |
| Store cycle counts | Handheld count app | CSV | Full opening count on day 0, then weekly rotating | Store × SKU | Used to true-up on-hand |
| Write-offs | Store system | CSV | Daily per store | Store × SKU × reason | Damage and expiry. Theft is out of scope, so recorded movements fully explain stock |
| Product master | ERP / PIM | Parquet, dated full extract | Day 0, then on change | SKU | Category, shelf life, cost, price, `extract_date`. One cost and one category change mid-period |
| Store master | ERP | Parquet, dated full extract | Day 0, then on change | Store | Region, banner, size, `extract_date` |

*Data:* fully synthetic, from a Python generator built as a day-by-day stock simulation. The only state is true on-hand per store × SKU (as lots with an expiry date) and DC shipments in transit. Each day it receives shipments and supplier deliveries, sells (capped by stock), writes off expired and damaged stock, ships from the DC below each SKU's reorder point, and on count days counts one rotating category per store. Because there is no theft, cycle counts equal the stock implied by the recorded movements, except where an anomaly hid a sale. Stores average 240–750 transactions a day by size. The catalogue is weighted like a real grocer: perishables (produce, dairy, bakery, meat) are 29% of SKUs but 48% of units sold. Each store × SKU reorders when stock may not last the 3-day maximum lead time plus a day (70% service level), and perishables are topped up only to what sells before expiry. A full year at 25 stores × 2,000 SKUs gives a 96% fill rate and expiry write-offs of about 6% of units sold, takes about 1.5 minutes locally and lands about 1.3 GB (14M POS lines). Dev holds 35 days (2025-11-19 to 12-23) plus what the nightly job adds. Prod was backfilled from 2025-11-19 to the day before go-live (2026-11-30, 377 days), so the nightly job continues from today rather than trailing the calendar. That backfill wrote about 19,000 files and 14.9M POS lines in 95 minutes as a serverless job: the simulation still takes about 1.5 minutes, and the rest is one write and rename per file through the volume mount.

*Seeded anomalies* (each type first appears on a fixed day inside the 14-day backfill, then at 2% per day):

| Anomaly | Where | Expected handling |
| --- | --- | --- |
| Unknown SKU | One POS line recorded as `SKU99999` | Quarantined in `silver.rejects`; count variance at that store |
| Resent transaction | A transaction repeated in the same POS file | Collapsed to one row by AUTO CDC |
| Missing POS file | One store-day never sent | Count variance at that store (gold) |
| Late POS file | A store-day lands two days late | Loaded when it arrives |
| Partial count | A cycle count missing some SKUs | Fewer count rows; no false variance |
| Out-of-order shipment events | `SHIPPED` events land after their `RECEIVED` events | Event-order sequencing keeps the receipt |

The generator runs as a serverless job and writes into the landing volume, one folder per source (`/pos/`, `/shipments/`, `/deliveries/`, `/write_offs/`, `/cycle_counts/`, `/products/`, `/stores/`). Output is reproducible: random draws are seeded by (seed, purpose, store, day), never by a shared random stream. Each run saves the simulation's state (stock lots, shipments in transit, the open deliveries batch, queued late files) to `_state/` in the landing volume after writing its files, and the next batch resumes from it, so a nightly run takes the same time however much history there is. Resumed batches match one long backfill file for file. Without usable state the generator replays from the start date once. Each file is written on the day it lands, which is later than its business date for late files, out-of-order events and the end of a deliveries batch. Landed files are write-once, like a real feed: each is written under a temporary name and renamed when complete, and existing files are never rewritten. A `next_days` parameter lands the next N days after the last simulated day, and an `until_before` date lands every day after the last simulated day up to the day before it; the nightly job passes its run date, so it always lands through yesterday.

## 5. Technical architecture

```mermaid
flowchart TD
    subgraph SRC["Sources (synthetic files)"]
        POS["POS sales<br/>daily, per store"]
        DC["DC shipments<br/>daily, incl. in-transit"]
        SUP["Supplier deliveries<br/>irregular, ad hoc files"]
        CNT["Cycle counts<br/>weekly, rotating categories"]
        WO["Write-offs<br/>damage, expiry"]
        MD["Master data<br/>product and store"]
    end

    SRC --> LAND["Landing volume<br/>new files picked up by Auto Loader"]

    subgraph PIPE["Lakeflow Declarative Pipelines, quality expectations at every step"]
        BRZ["Bronze<br/>raw copy, append-only<br/>plus file name, load time"] --> SLV["Silver<br/>typed, deduplicated<br/>movement ledger, dims"] --> GLD["Gold<br/>daily inventory, alerts<br/>star schema"]
    end

    LAND --> BRZ
    GLD --> DASH["AI/BI dashboard<br/>inventory health, shrink"]
    GLD --> GENIE["Genie space<br/>questions in plain English"]
    GLD --> ALERT["SQL alert<br/>missing POS file"]

    GOV["Unity Catalog: dev and prod catalogs, group grants, row filters, column masks, lineage"]
    OPS["Lakeflow Jobs: nightly run and file-arrival triggers, deployed from Git with Asset Bundles"]
```

Files land once in a governed volume, move through bronze, silver and gold in one declarative pipeline, and gold feeds every output. Governance and orchestration apply to every layer.

| Layer | Databricks component | What it does here |
| --- | --- | --- |
| Storage | Unity Catalog volume + Delta tables | Raw files and all tables under one catalog |
| Ingestion | Auto Loader | Picks up only new files; tolerates schema drift |
| Transformation | Lakeflow Declarative Pipelines | Bronze → silver → gold with expectations |
| Serving | Serverless SQL warehouse | Powers dashboards and Genie |
| BI | AI/BI dashboards, Genie | Visual and natural-language access |
| ML (roadmap phase 2) | MLflow, Model Serving optional | Demand forecast tracked and versioned |
| Governance | Unity Catalog | Permissions, row filters, masks, lineage, audit |
| Operations | Lakeflow Jobs, Asset Bundles | Scheduling, triggers, deployment from Git |

*Platform for the demo:* Databricks Free Edition. Spikes confirmed custom catalogs, groups, row filters and column masks on pipeline tables, Auto Loader from volumes, file-arrival triggers, Genie, SQL alerts, bundle deploys and audit and billing system tables. One gap: Unity Catalog lineage does not record volume file reads, so file-level lineage comes from the bronze `source_file` column (see section 7). A second: Free Edition can't create catalogs through the API (no metastore storage root), so each catalog is created once by hand with Default Storage and then bound to the bundle, which manages it from then on. Production target: Azure Databricks with ADLS storage.

## 6. Data model

| Layer | Table | Grain | Purpose |
| --- | --- | --- | --- |
| Bronze | `bronze.pos_sales_raw`, `bronze.shipments_raw`, `bronze.deliveries_raw`, `bronze.write_offs_raw`, `bronze.cycle_counts_raw`, `bronze.products_raw`, `bronze.stores_raw` (one per source) | As received | Raw copy plus `source_file` and `load_ts`; append-only. CSV columns stay strings; Parquet keeps its file types |
| Silver | `silver.sales_line` | Transaction line | Typed; deduplicated by AUTO CDC (SCD type 1) on `transaction_id`, `line_number`, sequenced by `load_ts` |
| Silver | `silver.inventory_movement` | Movement event | Sales, DC receipts (on received date), supplier deliveries and write-offs unified as +/− quantities. A materialized view: its inputs include AUTO CDC targets, which update rows, and a streaming read needs append-only input |
| Silver | `silver.shipment_line` | Shipment line | `SHIPPED` and `RECEIVED` events merged by AUTO CDC (SCD type 1), sequenced by event date then event type, so a late `SHIPPED` event can't undo a receipt. `received_date IS NULL` = in transit |
| Silver | `silver.delivery_line` | Delivery line | Supplier deliveries, typed; append-only |
| Silver | `silver.write_off` | Store × SKU × date × reason | Write-offs, typed; append-only |
| Silver | `silver.cycle_count` | Store × SKU × count date | Counted quantities (`FULL` day-0, weekly `CYCLE`); acts as the on-hand reset point. Append-only |
| Silver | `silver.dim_product` | SKU version (SCD type 2) | AUTO CDC history on category, cost and price, sequenced by `extract_date`; valid from `__START_AT` to `__END_AT` |
| Silver | `silver.dim_store` | Store | Current store master (AUTO CDC, SCD type 1) |
| Silver | `silver.rejects` | Rejected row | Rows that failed a silver check, from every source (section 8) |
| Gold | `gold.fct_inventory_daily` | Store × SKU × day | Full grid from the day-0 count: `on_hand`, `in_transit`, `sold_qty`, `received_qty`, `expired_qty`, `damaged_qty`, `counted_qty`, `count_variance`, `last_count_date`, `days_since_count`, `avg_daily_sales_28d`, `days_of_supply`, and the `category`, `unit_cost` and `unit_price` valid that day. Materialized view clustered by store and date |
| Gold | `gold.fct_stock_alerts` | Store × SKU × day × alert | `OUT_OF_STOCK`, `LOW`, `OVERSTOCK` or `STALE_COUNT`, with the triggering value and threshold |
| Gold | `gold.alert_threshold` | Category | Low and overstock days of supply, minimum excess units for overstock, stale-count days. Kept as data so thresholds change without new logic |
| Gold | `gold.store_daily_files` | Store × business date | Whether the store's POS file has landed; feeds the missing-file SQL alert |
| Gold | `gold.dim_date`, `gold.dim_product`, `gold.dim_store` | — | Star-schema dimensions for BI and Genie; `dim_product` holds current versions, facts hold the version valid each day. `dim_date.is_complete` marks days every source has landed for (the supplier deliveries batch bounds it); reports treat the latest complete day as today |

**Key logic:** on-hand at close = quantity at the last count + net movements since that count (the day-0 full count is the first). On a count day, count variance = counted − the on-hand expected from the previous count; it is the shrink signal. In-transit = DC units shipped but not yet received. Days of supply = on-hand ÷ average daily sales over the last 28 days (fewer at the start). Alerts: out of stock at on-hand ≤ 0; low below 2 days of supply; overstock above 7 days (Produce, Bakery, Meat), 12 (Dairy) or 21 (others) **and** at least 3 units beyond that cover, since a slow mover's 1–3 unit minimum is otherwise 30+ days of supply; stale count above 63 days, one missed rotation of weekly category counts.

## 7. Governance and security

- **Namespace:** one catalog per environment (`grocery_dev`, `grocery_prod`), schemas `bronze`, `silver`, `gold`, plus a `landing` volume in `bronze` for raw files (`/Volumes/<catalog>/bronze/landing/<source>/`). Two support schemas sit outside the medallion: `governance` (the access map and policy functions) and `ops` (the pipeline event log, `grocery_etl_event_log`).
- **Groups, not users:** `store_managers`, `merchants`, `replenishment_analysts`, `finance`, `data_engineers`. Grants go to groups only.
- **Least privilege:** analysts get `SELECT` on `gold` only; engineers own `bronze` and `silver`. As built: `data_engineers` has `ALL PRIVILEGES` on the catalog; the four analyst groups have `USE CATALOG` on the catalog and `USE SCHEMA` + `SELECT` on `gold`.
- **Grants as code:** catalog, schema and volume grants are declared in the Asset Bundle, so every deploy reapplies them and drift is visible in review.
- **Protected storage:** the catalog and landing volume are marked `prevent_destroy` in the bundle, so tearing down a deployment can't delete raw files.
- **Row filter:** `governance.store_category_filter(store_id, category)` on `gold.fct_inventory_daily` and `gold.fct_stock_alerts`. `data_engineers`, `finance` and `replenishment_analysts` see every row; other groups see the stores or categories mapped to them in `governance.access_map` (demo: `store_managers` → S001, `merchants` → Dairy and Bakery). The mapping holds group names, never user emails, so it lives in the public repo.
- **Column mask:** `governance.cost_mask` shows `unit_cost` to `finance` only, in `gold.fct_inventory_daily` and `gold.dim_product`. Silver keeps cost unmasked for engineers.
- **How it's applied:** pipeline SQL can't create functions, so an `apply_governance` job (a Python entry point in the project wheel) runs `src/governance/policies.sql` against the target catalog before the pipeline. It is idempotent. Gold tables declare their columns with the `MASK` and `WITH ROW FILTER` clauses. The `governance` schema has no analyst grants.
- **Pipeline identity:** `fct_stock_alerts` reads the filtered fact, so the pipeline must run as an identity the filter lets see every row (a `data_engineers` member). Production would run it as a service principal, or build the fact unfiltered in silver and expose a filtered copy in gold.
- **Verified in dev** (membership switched in the UI; groups are account-level, so the workspace API can't change them):

  | As a member of only | Fact rows | Alerts | `unit_cost` |
  | --- | --- | --- | --- |
  | `store_managers` | 72,000 (S001) | 9,243 | NULL |
  | `merchants` | 268,200 (Dairy, Bakery; 25 stores) | 68,840 | NULL |
  | `finance` | 1,800,000 | 256,346 | Visible |
  | `replenishment_analysts` | 1,800,000 | 256,346 | NULL |
  | `data_engineers` | 1,800,000 | 256,346 | NULL |

  Prod uses the same functions, groups and access map; the persona matrix was not re-run there.

  Not yet verified: whether a reader who doesn't own the functions needs `EXECUTE` on them (the docs only state it for assigning them). If a non-owner query fails, grant `EXECUTE` on both functions and `USE SCHEMA` on `governance` to the analyst groups.
- **Lineage and audit:** Unity Catalog lineage traces gold back to bronze tables and records which pipeline run or query wrote each table. UC lineage doesn't capture reads from the landing volume, so every bronze row carries `source_file` (from `_metadata.file_path`) for the last hop to the landing file, backed by the pipeline event log. `system.access.audit` covers access audit.
- **Tags:** cost columns (`unit_cost` in `silver.dim_product`, `gold.dim_product`, `gold.fct_inventory_daily`) carry `sensitivity = cost`, set by `apply_governance`; they survive pipeline refreshes. No customer or personal data is in scope.

## 8. Data quality and observability

| Check | Layer | On failure |
| --- | --- | --- |
| Required keys present and castable (store, SKU, date, IDs) | Silver | Quarantine to `silver.rejects` as `MISSING_KEY` |
| Values valid (quantity and price castable, known event type or reason) | Silver | Quarantine as `INVALID_VALUE` |
| SKU exists in product master (any version) | Silver | Quarantine as `UNKNOWN_SKU` |
| Quantity within plausible range | Silver | Warn and keep |
| No duplicate transaction lines | Silver | Deduplicate on key (AUTO CDC) |
| On-hand never negative after count true-up | Gold | Warn-only expectation `on_hand_not_negative`; negative rows stay for review. They are deliveries not yet landed: in prod, 302 rows, all on the day after the latest complete day |
| Counts reconcile with recorded movements | Gold | Warn-only expectation `count_reconciles` (`count_variance = 0`). With no theft in the simulation, it checks the whole movement ledger end to end; violations should be only the injected anomalies and recent days still waiting on late files or a deliveries batch |
| On-hand equals the count on count days; in-transit never negative | Gold | Warn-only expectations `on_hand_equals_count_on_count_days` and `in_transit_not_negative`; regression guards on the on-hand and in-transit formulas |
| Each store reported today | Gold (`store_daily_files`) | Warn-only expectation `pos_file_landed`; a Databricks SQL alert notifies the data team |

**How rejects work:** expectations can drop or warn but can't route rows, so each source has three parts. A checked view casts the bronze strings with `try_cast` and gives each row one `reject_reason` (the first failing check). A valid view drops rows with a reason through an `EXPECT … ON VIOLATION DROP ROW` expectation, which records pass rates in the event log. An append flow writes the same rows to `silver.rejects`. The rules live once, in the checked view.

`silver.rejects` columns: `source`, `reject_reason`, `source_file`, `load_ts`, `raw_record` (the bronze row as JSON, values as received), `rejected_at`. `source_file` traces every reject to its landing file, because Unity Catalog lineage stops at bronze. The SKU check runs once per row against `dim_product`, so a SKU added to the master later doesn't un-reject earlier rows without a full refresh.

**Observability:** pipeline event log for expectation pass rates, job failure notifications, and a small health dashboard showing freshness and reject counts per source.

## 9. Orchestration, CI/CD and environments

- **Orchestration:** a `nightly` Lakeflow Job at 05:00 Mountain runs `generate_data` (`until_before` = the run date, the simulated source feed) and `apply_governance` in parallel, then refreshes the pipeline; gold is fresh by 06:00 and the missing-file SQL alert checks at 06:30. It runs as the deploying user, who must be in `data_engineers` so alerts are built from every row, and emails them on failure. There is no dashboard refresh task: dashboards run with viewer credentials, so a job refresh would only cache the job owner's view. The POS file-arrival job (refresh 2 minutes after the last POS file) stays active in dev for demos and is paused in prod, where it would collide with the nightly refresh. Schedules are paused in dev by the `trigger_pause_status` preset and the `schedule_pause_status` variable. A missed night catches up on the next run, which lands every day through yesterday.
- **Code in Git:** notebooks and pipeline definitions in a repo; Databricks Git folders for development.
- **Asset Bundles:** the catalog, schemas, landing volume, grants, jobs and pipeline are all defined in the bundle and deployed to `dev` and `prod` targets. Each target points at its own catalog. The `dev` target doesn't use development mode, because that renames schemas per user (`dev_<user>_bronze`) and breaks fixed landing paths; the catalog already isolates dev from prod. Its useful defaults (paused schedules, pipeline development mode) are set explicitly.
- **CI/CD:** GitHub Actions runs ruff, pytest on the data generator and `databricks bundle validate` on pull requests, and deploys to `dev` on merge to `main`. The workflow only runs when the bundle or the workflow changes, so docs-only changes skip it. It authenticates with a personal access token stored as a GitHub environment secret. Prod deploys stay manual. Pipeline logic is SQL; data correctness is enforced in-pipeline by expectations rather than unit tests. Code lives in a public GitHub repo; no workspace URLs or tokens committed (GitHub secrets only).
- **Environments:** demo uses one workspace with dev and prod catalogs; production would use separate workspaces. Because they share a workspace, workspace-level names differ by target: the pipeline is `grocery_etl_<target>`, and dev dashboards and the dev Genie space carry a "(dev)" suffix.
- **Prod bootstrap** (once, by hand; the nightly job takes over afterwards):
  1. Create `grocery_prod` in the UI and bind it: `databricks bundle deployment bind grocery grocery_prod -t prod`.
  2. `databricks bundle deploy -t prod`. Everything deploys except the Genie space, which needs its gold tables to exist.
  3. `databricks bundle run apply_governance -t prod`: creates the policy functions gold refers to.
  4. `databricks bundle run generate_data -t prod --params days=377`: lands the backfill, from 2025-11-19 to the day before go-live (the job defaults to 14 days). It must come before the first pipeline run, because Auto Loader can't infer a schema from an empty folder.
  5. `databricks bundle run grocery_etl -t prod`: first full build.
  6. `databricks bundle deploy -t prod` again: creates the Genie space.
  7. `databricks bundle run apply_governance -t prod` again: applies the cost tags skipped in step 3.

  Measured on 2026-12-01: backfill 95 minutes, first pipeline build 7.0 minutes (gold about 3.7), governance under 3 minutes per run.

## 10. Consumption

All consumption objects are bundle resources (`resources/dashboards.yml`, `inventory.genie_space.yml`, `missing_pos_file.alert.yml`), pointed at each target's catalog and the SQL warehouse looked up by name. Dashboards run with each viewer's credentials (`embed_credentials: false`), and Genie answers run as the asking user, so row filters and the cost mask apply everywhere. "Today" means the latest complete day.

| Output | Built with | For | Example question it answers |
| --- | --- | --- | --- |
| Inventory health dashboard: stores and categories | AI/BI dashboard, store filter | Store managers, merchants, replenishment | How many SKUs are out of stock, low or overstocked today, and in which categories? |
| Inventory health dashboard: shrink | Same dashboard, second page | Finance (cost), merchants | Which stores have the largest count variances and expiry write-offs? |
| Data health dashboard | AI/BI dashboard over bronze, silver and the event log | Data platform team | Which POS files are missing, what was rejected, which expectations failed? |
| Natural-language space | Genie over the six gold tables, with instructions and three example queries | Merchants and other analysts | Which SKUs were overstocked in Alberta last week? |
| Missing POS file alert | SQL alert on `gold.store_daily_files`, 06:30 Mountain daily | Data platform team | Did every store's POS file land for yesterday? A missed or failed nightly run counts as every store missing |
| Demand forecast (roadmap phase 2) | Notebook + MLflow, results written to gold | Replenishment analyst | How many units of SKU X will store Y sell next week? |

## 11. Key design decisions and trade-offs

| Decision | Chosen | Alternative | Why |
| --- | --- | --- | --- |
| Table format | Delta Lake | Hudi (used on AWS before) | Native to Databricks; Unity Catalog, liquid clustering and pipelines built around it |
| Data layout | Liquid clustering on store and date | Hive-style year/month partitions | Avoids small-partition problems; keys can change without rewriting |
| Ingestion | Auto Loader | Manual file listing or COPY INTO | Tracks processed files; handles irregular arrivals and schema drift |
| Pipeline framework | Lakeflow Declarative Pipelines | Hand-written notebook jobs | Built-in expectations, dependency handling, less custom code |
| Gold modelling | Star schema | One wide table | Serves several personas and Genie; wide tables added only for a single dashboard if needed |
| Inventory method | Movement ledger + count true-up | Rely on store system's on-hand field | Explains every change; supports shrink analysis |
| Compute | Serverless | Classic clusters | No tuning, pay per use, fits bursty nightly batch |
| Access control | Row filters and column masks | Separate views per role | One table, policies in one place |
| Pipeline language | SQL; Python only where it clearly helps | All Python | Most readable for reviewers; CI tests the generator, and pipeline correctness comes from expectations |
| Bronze typing | CSV columns kept as strings | Type inference on read | Nothing is lost or mistyped on arrival; inference can drift between batches. Silver owns typing |
| Landing files | Write-once, temp name then rename, extension filter on read | Overwrite in place | Auto Loader ignores rewritten files, so a partial file once loaded would never be fixed; readers never see half-written files |
| Catalog provisioning | Created by hand once, then bound to the bundle | Bundle creates the catalog | Free Edition can't create catalogs through the API; binding still puts grants and settings under version control |
| Dev isolation | Separate catalog per environment | Development mode's per-user schema prefixes | One developer; fixed paths like `grocery_dev.bronze.landing` keep code and docs simple |
| CI/CD identity | Personal access token | Service principal with workload identity federation | Fine for a one-person demo; production would use a service principal with least-privilege grants and no long-lived secret |
| Generator model | Day-by-day stock simulation | Independent random sales per day | Sales capped by stock make stock-outs and the gold on-hand formula meaningful |
| Generator continuity | Save the simulation state after each run and resume from it | Replay from the start date every run; rebuild state from the landed files | Replaying took 20.5 minutes for one day in prod after a year of history and grew daily; resuming takes under a second locally. Rebuilding from files would need about two months of reads to reach every SKU's last count, couldn't recover lot expiry dates, and would make the generator depend on the pipeline it feeds |
| Theft | Out of scope | Unrecorded theft in the simulation | Recorded movements then explain stock exactly, so silver reconciles against cycle counts with no hidden truth data; count variance traces to anomalies |
| Anomaly scheduling | Fixed first occurrence inside the 14-day backfill, then 2% per day | Random only, or fixed only | Every backfill holds one of each, so tests are deterministic; later batches still get surprises |
| Master data files | Dated full extracts with an `extract_date` column | Undated overwrite, or date parsed from the file name | Feeds SCD type 2; sequencing on a real column, not `load_ts` (ties when extracts load together) or the file name. Called extracts because "snapshot" already means a Delta table version and a periodic snapshot fact |
| Silver deduplication | AUTO CDC on natural keys | Window-based dedup in a materialized view | Incremental; a resent transaction collapses without reprocessing history. Shipments sequence by event order so late files can't undo receipts |
| Quarantine | Checked view + valid view + append flow to `silver.rejects` | Expectations alone | Expectations can't route rows; rejects stay reviewable with their raw values and landing file |
| `inventory_movement` | Materialized view | Streaming table | Its inputs are AUTO CDC targets, which update rows; streaming reads need append-only input |
| Deliveries and write-offs | Own typed silver tables | Cast inside `inventory_movement` from bronze | Same checks and rejects as every other source |
| Generator realism | Category-weighted catalogue, about 3× the transactions per store, and a service-level reorder rule capped by shelf life | Keep volume and only tune reorder levels, or range slow perishables out of some stores | At 2,000 SKUs and the original volume, slow perishables sold too slowly to avoid expiry (~30% waste, 85% fill); reorder tuning alone left ~19% waste. Ranging would need assortment data in gold to avoid false out-of-stock alerts. Cost: POS volume triples (~14M lines a year) |
| On-hand basis | Last count + net movements since that count | Day-0 count + every movement since | Counts correct the books, as in a store; the gap at each count is the shrink signal |
| `fct_inventory_daily` build | Materialized view over a full store × SKU × day grid | Job appending one day at a time | Inputs are AUTO CDC targets and materialized views, so it can't stream; a grid gives every day a row. ~46 s for 1.8M rows in dev |
| Product attributes in facts | Version valid on the day (SCD type 2 range join) | Current version | A cost change doesn't rewrite past margins |
| Alert thresholds | Per-category table; overstock also needs ≥ 3 excess units | Hard-coded numbers; days of supply alone | Tunable as data. Days of supply alone flagged 13–16% of store × SKUs a day, mostly slow movers at their minimum stock; the excess-unit rule brings it to 1.5% |
| Applying policies | `apply_governance` job running `policies.sql` with `${catalog}` substituted, before the pipeline | SQL file task with job parameters; manual SQL | Pipelines can't create functions; the docs disagree on SQL-file parameter syntax; a job keeps the policy as code per target |
| Pipeline identity under row filters | Run the pipeline as a `data_engineers` member | Unfiltered fact in silver plus a filtered gold copy | Alerts read the filtered fact, so they need a full-visibility runner. The silver copy removes that dependency at the cost of a second 18M-row table: the production option |
| Incremental refresh of gold | Accept full recompute | Restructure to avoid the grid cross join | The grid and the row filter both block incremental refresh. Measured: ~46 s for 1.8M rows in dev, about 3.7 minutes of a 7-minute first build for 18.9M rows in prod, well inside the 05:00–06:00 window |
| Consumption objects | Dashboards, Genie space and SQL alert as bundle resources | Created by hand with setup notes | The CLI supports all three; prod gets identical objects pointed at its catalog |
| Dashboard credentials | Viewer's credentials (`embed_credentials: false`) | Publisher's embedded credentials | Embedded credentials would bypass row filters and the cost mask |
| Data health view | Separate dashboard for `data_engineers` | A page in the inventory dashboard | Its queries read bronze, silver and the event log, which analysts can't access |
| What "today" means | Latest complete day (`dim_date.is_complete`) | Latest loaded day | Supplier deliveries land in 1–3 day batches; on the latest loaded day Bakery and Dairy look out of stock (dev: 1,059 vs 728 Bakery store × SKUs) |
| Nightly orchestration | One job: generate and apply governance in parallel, then the pipeline; reuses the existing jobs via `run_job_task` | Separate schedules per job; file-arrival trigger only | One schedule and one failure email; task dependencies guarantee governance exists before gold builds. The prod file trigger is paused to avoid a second, colliding refresh |
| Missed-run detection and recovery | Alert on yesterday's expected files; nightly lands every day through yesterday | Alert on the latest landed date; land exactly one day per run | The first design missed a night silently on 2026-12-07: with no run, nothing failed, and the latest landed day was complete. Checking the expected date catches missed, failed and stale runs alike; catching up to yesterday makes recovery automatic |
| Table names in pipeline SQL | `${catalog}.<schema>.<table>` via a pipeline parameter | Hardcoded catalog, or two-part names | Fully qualified and the same SQL deploys to dev and prod |
| Prod backfill length | Start date to yesterday (377 days) | Exactly 365 days | At the time the nightly job added only the day after the latest file, so a backfill that ended in the past would have left prod trailing the calendar |
| Genie space on a new catalog | Two deploys: the second creates the space once gold exists | Create the space by hand; split it into its own bundle | The Genie API rejects tables that don't exist yet. A one-time second deploy keeps it a bundle resource with no extra config |

**What I'd change in production**

- Separate dev and prod workspaces, deployed by a service principal with workload identity federation instead of a personal access token.
- Run the pipeline as a service principal, and build the fact unfiltered in silver with a filtered gold copy, so alerts don't depend on the runner's group membership.
- Limit the gold recompute to a recent window, appending older days separately, once refresh time grows with history.
- Alert and failure emails to a team list with an on-call rotation and a freshness SLA, instead of the deploying user.
- Streaming POS ingest where same-day stock matters (roadmap phase 3).

## 12. Cost, risks, roadmap and success metrics

**Cost.** Serverless compute billed per use, nightly batch only, and cost tracked from `system.billing.usage`. Levers: the nightly schedule is the only prod refresh (the file-arrival trigger is paused there); dev schedules are paused; gold is clustered by store and date; and dashboards run on the shared serverless starter warehouse. The prod bootstrap used roughly 1 DBU for the full-year backfill job and about 1.3 DBU for the first pipeline build (billing records as of the next day).

**Risks**

| Risk | Mitigation |
| --- | --- |
| Count data is late or partial | Carry forward last count; flag the store as stale (`STALE_COUNT` after 63 days) |
| SKU codes differ across sources | Unknown SKUs quarantined as `UNKNOWN_SKU` in `silver.rejects` and shown on the data health dashboard |
| Genie gives a wrong answer | Curated gold tables, column comments, instructions and example queries; ten validation questions checked against SQL in dev and prod |
| A source file is missing or late | `store_daily_files` and the 06:30 missing-file alert; reports use the latest complete day |
| The pipeline runs as someone outside `data_engineers` | Alerts would be built from that runner's rows only. Documented on the nightly job; production fix in section 11 |
| A missed nightly run | The 06:30 alert checks yesterday's date, so it fires when nothing landed; the next run lands every missed day. Seen on 2026-12-07, when the scheduler didn't trigger the run |

**Roadmap**

1. **Phase 1 (demo, done):** batch sources → gold inventory and alerts → dashboards, Genie and the missing-file alert, in dev and prod.
2. **Phase 2:** demand forecast, replenishment suggestions.
3. **Phase 3:** streaming POS, supplier and distribution-centre integration.

**Success metrics** (targets for a real rollout, measured against the first quarter after go-live): out-of-stock store × SKU days down 20%, analyst time spent reconciling down 10 hours a week, and gold fresh by 06:00 on 99% of days. For reference, the synthetic prod year runs at 7.2% of store × SKU days out of stock and a 96% fill rate.
