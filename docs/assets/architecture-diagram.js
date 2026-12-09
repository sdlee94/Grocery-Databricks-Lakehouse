// Architecture diagram shown on docs/architecture.html.
// Edit with docs/architecture-editor.html, which saves this file.
window.ARCHITECTURE_DIAGRAM = {
 "width": 1000,
 "height": 640,
 "grid": 10,
 "shapes": [
  {
   "id": "z_sources",
   "type": "zone",
   "x": 10,
   "y": 10,
   "w": 150,
   "h": 350,
   "title": "Sources"
  },
  {
   "id": "z_landing",
   "type": "zone",
   "x": 172,
   "y": 10,
   "w": 126,
   "h": 350,
   "title": "Landing"
  },
  {
   "id": "z_pipeline",
   "type": "zone",
   "x": 310,
   "y": 10,
   "w": 440,
   "h": 350,
   "title": "Lakeflow pipeline"
  },
  {
   "id": "z_consumption",
   "type": "zone",
   "x": 762,
   "y": 10,
   "w": 228,
   "h": 350,
   "title": "Consumption"
  },
  {
   "id": "z_governance",
   "type": "zone",
   "x": 10,
   "y": 380,
   "w": 980,
   "h": 115,
   "title": "Governance in Unity Catalog"
  },
  {
   "id": "z_operations",
   "type": "zone",
   "x": 10,
   "y": 510,
   "w": 980,
   "h": 120,
   "title": "Operations"
  },
  {
   "id": "h_bronze",
   "type": "text",
   "x": 380,
   "y": 62,
   "text": "Bronze",
   "color": "--bronze",
   "align": "middle",
   "style": "colhead"
  },
  {
   "id": "h_silver",
   "type": "text",
   "x": 530,
   "y": 62,
   "text": "Silver",
   "color": "--silver",
   "align": "middle",
   "style": "colhead"
  },
  {
   "id": "h_gold",
   "type": "text",
   "x": 680,
   "y": 62,
   "text": "Gold",
   "color": "--gold",
   "align": "middle",
   "style": "colhead"
  },
  {
   "id": "gen",
   "type": "node",
   "x": 85,
   "y": 190,
   "s": 56,
   "icon": "gear",
   "fill": "",
   "label": [
    "generate_data"
   ],
   "labelPos": "below",
   "name": "generate_data",
   "kind": "Python wheel job",
   "file": "src/generator/",
   "what": "Day-by-day stock simulation for 25 stores and 2,000 SKUs. Sales are capped by stock, so stock-outs and shrink are real signals, and seeded anomalies test every quality check."
  },
  {
   "id": "volume",
   "type": "node",
   "x": 235,
   "y": 190,
   "s": 56,
   "icon": "folder",
   "fill": "",
   "label": [
    "Landing",
    "volume"
   ],
   "labelPos": "below",
   "name": "Landing volume",
   "kind": "CSV and Parquet files",
   "file": "resources/namespace.yml",
   "what": "One folder per source: POS, shipments, deliveries, write-offs, cycle counts, product and store extracts. Files are written once and never changed."
  },
  {
   "id": "bronze",
   "type": "node",
   "x": 380,
   "y": 190,
   "s": 56,
   "icon": "db",
   "fill": "--bronze",
   "label": [
    "Raw tables"
   ],
   "labelPos": "below",
   "name": "Raw tables",
   "kind": "bronze, Auto Loader",
   "file": "transformations/bronze/",
   "what": "Seven append-only tables, values exactly as received, plus the source file and load time of every row."
  },
  {
   "id": "silver",
   "type": "node",
   "x": 530,
   "y": 120,
   "s": 56,
   "icon": "db",
   "fill": "--silver",
   "label": [
    "Clean tables"
   ],
   "labelPos": "below",
   "name": "Clean tables",
   "kind": "silver, AUTO CDC",
   "file": "transformations/silver/",
   "what": "Typed and deduplicated sales, shipments, deliveries, write-offs and counts, a unified movement ledger, and product history as SCD type 2."
  },
  {
   "id": "rejects",
   "type": "node",
   "x": 530,
   "y": 265,
   "s": 56,
   "icon": "inbox",
   "fill": "",
   "label": [
    "Rejects"
   ],
   "labelPos": "below",
   "name": "Rejects",
   "kind": "silver quarantine table",
   "file": "silver/rejects.sql",
   "what": "Every row that failed a check, with its reason, raw values and landing file."
  },
  {
   "id": "gold",
   "type": "node",
   "x": 680,
   "y": 120,
   "s": 56,
   "icon": "db",
   "fill": "--gold",
   "label": [
    "Inventory fact"
   ],
   "labelPos": "below",
   "name": "Inventory fact",
   "kind": "gold star schema",
   "file": "gold/fct_inventory_daily.sql",
   "what": "On-hand, in-transit, movements, count variance and days of supply per store, SKU and day, with date, store and product dimensions."
  },
  {
   "id": "alerts",
   "type": "node",
   "x": 680,
   "y": 265,
   "s": 56,
   "icon": "warn",
   "fill": "--gold",
   "label": [
    "Stock alerts"
   ],
   "labelPos": "below",
   "name": "Stock alerts",
   "kind": "gold materialized view",
   "file": "gold/fct_stock_alerts.sql",
   "what": "Out of stock, low, overstock and stale-count flags per store, SKU and day, driven by a per-category threshold table."
  },
  {
   "id": "dashinv",
   "type": "node",
   "x": 800,
   "y": 80,
   "s": 44,
   "icon": "chart",
   "fill": "",
   "label": [
    "Inventory health"
   ],
   "labelPos": "right",
   "name": "Inventory health",
   "kind": "AI/BI dashboard",
   "file": "src/dashboards/",
   "what": "Alerts by store and category, stock cover, count variance and write-offs, for store managers, merchants and finance."
  },
  {
   "id": "genie",
   "type": "node",
   "x": 800,
   "y": 155,
   "s": 44,
   "icon": "chat",
   "fill": "",
   "label": [
    "Genie space"
   ],
   "labelPos": "right",
   "name": "Genie space",
   "kind": "questions in English",
   "file": "resources/inventory.genie_space.yml",
   "what": "Natural-language questions over six gold tables, with instructions and example SQL."
  },
  {
   "id": "sqlalert",
   "type": "node",
   "x": 800,
   "y": 230,
   "s": 44,
   "icon": "bell",
   "fill": "",
   "label": [
    "Missing file alert"
   ],
   "labelPos": "right",
   "name": "Missing file alert",
   "kind": "SQL alert, 06:30 daily",
   "file": "resources/missing_pos_file.alert.yml",
   "what": "Emails the owner when a store's POS file is missing for the latest business day."
  },
  {
   "id": "dashdata",
   "type": "node",
   "x": 800,
   "y": 305,
   "s": 44,
   "icon": "pulse",
   "fill": "",
   "label": [
    "Data health"
   ],
   "labelPos": "right",
   "name": "Data health",
   "kind": "AI/BI dashboard",
   "file": "src/dashboards/",
   "what": "Missing files, latest loads, rejects and expectation results, for the data team."
  },
  {
   "id": "uc",
   "type": "node",
   "x": 95,
   "y": 440,
   "s": 44,
   "icon": "layers",
   "fill": "",
   "label": [
    "Catalogs"
   ],
   "labelPos": "below",
   "name": "Catalogs per environment",
   "kind": "grocery_dev, grocery_prod",
   "file": "resources/namespace.yml",
   "what": "One catalog per environment with bronze, silver and gold schemas, plus governance and ops."
  },
  {
   "id": "grants",
   "type": "node",
   "x": 255,
   "y": 440,
   "s": 44,
   "icon": "people",
   "fill": "",
   "label": [
    "Group grants"
   ],
   "labelPos": "below",
   "name": "Group grants",
   "kind": "declared in the bundle",
   "file": "resources/namespace.yml",
   "what": "Five groups: data engineers, store managers, merchants, replenishment analysts and finance. Unity Catalog grants name groups, never people."
  },
  {
   "id": "rowfilter",
   "type": "node",
   "x": 415,
   "y": 440,
   "s": 44,
   "icon": "funnel",
   "fill": "",
   "label": [
    "Row filter"
   ],
   "labelPos": "below",
   "name": "Row filter",
   "kind": "by store and category",
   "file": "src/governance/policies.sql",
   "what": "Store managers see their store, merchants their categories; other groups see every row."
  },
  {
   "id": "mask",
   "type": "node",
   "x": 575,
   "y": 440,
   "s": 44,
   "icon": "eyeoff",
   "fill": "",
   "label": [
    "Cost mask"
   ],
   "labelPos": "below",
   "name": "Cost mask",
   "kind": "column mask",
   "file": "src/governance/policies.sql",
   "what": "Unit cost is visible to finance only and NULL for everyone else."
  },
  {
   "id": "tags",
   "type": "node",
   "x": 735,
   "y": 440,
   "s": 44,
   "icon": "tag",
   "fill": "",
   "label": [
    "Tags"
   ],
   "labelPos": "below",
   "name": "Sensitivity tags",
   "kind": "column tags",
   "file": "src/governance/policies.sql",
   "what": "Cost columns tagged sensitivity = cost in silver and gold."
  },
  {
   "id": "lineage",
   "type": "node",
   "x": 895,
   "y": 440,
   "s": 44,
   "icon": "lineage",
   "fill": "",
   "label": [
    "Lineage"
   ],
   "labelPos": "below",
   "name": "Lineage",
   "kind": "Unity Catalog + source_file",
   "file": "transformations/bronze/",
   "what": "Unity Catalog traces gold back to bronze; each bronze row names the landing file it came from."
  },
  {
   "id": "ci",
   "type": "node",
   "x": 255,
   "y": 572,
   "s": 44,
   "icon": "branch",
   "fill": "",
   "label": [
    "GitHub Actions"
   ],
   "labelPos": "below",
   "name": "GitHub Actions",
   "kind": "test, validate, deploy",
   "file": ".github/workflows/bundle.yml",
   "what": "Tests and bundle validation on every pull request; deploys to dev on merge. Prod deploys stay manual."
  },
  {
   "id": "bundles",
   "type": "node",
   "x": 415,
   "y": 572,
   "s": 44,
   "icon": "box",
   "fill": "",
   "label": [
    "Bundles"
   ],
   "labelPos": "below",
   "name": "Bundles",
   "kind": "dev and prod targets",
   "file": "databricks.yml",
   "what": "Catalog, schemas, grants, pipeline, jobs, dashboards, Genie and the alert, all defined as code and deployed per target."
  },
  {
   "id": "nightly",
   "type": "node",
   "x": 95,
   "y": 572,
   "s": 44,
   "icon": "clock",
   "fill": "",
   "label": [
    "Nightly job"
   ],
   "labelPos": "below",
   "name": "Nightly job",
   "kind": "05:00 Mountain",
   "file": "resources/nightly.job.yml",
   "what": "Lands the next day of files and reapplies governance in parallel, then refreshes the pipeline. Emails on failure."
  },
  {
   "id": "serverless",
   "type": "node",
   "x": 575,
   "y": 572,
   "s": 44,
   "icon": "bolt",
   "fill": "",
   "label": [
    "Serverless"
   ],
   "labelPos": "below",
   "name": "Serverless compute",
   "kind": "jobs, pipeline, SQL",
   "file": "resources/",
   "what": "Every job, the pipeline and the SQL warehouse run serverless: no clusters to size or leave running."
  },
  {
   "id": "eventlog",
   "type": "node",
   "x": 735,
   "y": 572,
   "s": 44,
   "icon": "log",
   "fill": "",
   "label": [
    "Event log"
   ],
   "labelPos": "below",
   "name": "Pipeline event log",
   "kind": "ops schema",
   "file": "resources/grocery_etl.pipeline.yml",
   "what": "Every update, flow and expectation result, at a fixed name the data health dashboard reads."
  },
  {
   "id": "billing",
   "type": "node",
   "x": 895,
   "y": 572,
   "s": 44,
   "icon": "receipt",
   "fill": "",
   "label": [
    "Billing tables"
   ],
   "labelPos": "below",
   "name": "Billing tables",
   "kind": "system.billing.usage",
   "file": "",
   "what": "Compute used per job and pipeline, read with SQL."
  }
 ],
 "edges": [
  {
   "id": "e1",
   "type": "data",
   "from": {
    "id": "gen",
    "side": "e",
    "t": 0.5
   },
   "to": {
    "id": "volume",
    "side": "w",
    "t": 0.5
   },
   "route": "curved",
   "points": []
  },
  {
   "id": "e3",
   "type": "data",
   "from": {
    "id": "volume",
    "side": "e",
    "t": 0.5
   },
   "to": {
    "id": "bronze",
    "side": "w",
    "t": 0.5
   },
   "route": "curved",
   "points": []
  },
  {
   "id": "e4",
   "type": "data",
   "from": {
    "id": "bronze",
    "side": "e",
    "t": 0.5
   },
   "to": {
    "id": "silver",
    "side": "w",
    "t": 0.5
   },
   "route": "curved",
   "points": []
  },
  {
   "id": "e5",
   "type": "reject",
   "from": {
    "id": "bronze",
    "side": "e",
    "t": 0.5
   },
   "to": {
    "id": "rejects",
    "side": "w",
    "t": 0.5
   },
   "route": "curved",
   "points": [],
   "label": {
    "text": "quarantine",
    "dx": -35,
    "dy": 69
   }
  },
  {
   "id": "e6",
   "type": "data",
   "from": {
    "id": "silver",
    "side": "e",
    "t": 0.5
   },
   "to": {
    "id": "gold",
    "side": "w",
    "t": 0.5
   },
   "route": "curved",
   "points": []
  },
  {
   "id": "e7",
   "type": "data",
   "from": {
    "id": "gold",
    "side": "s",
    "t": 0.5
   },
   "to": {
    "id": "alerts",
    "side": "n",
    "t": 0.5
   },
   "route": "straight",
   "points": []
  },
  {
   "id": "e8",
   "type": "data",
   "from": {
    "id": "gold",
    "side": "e",
    "t": 0.5
   },
   "to": {
    "id": "dashinv",
    "side": "w",
    "t": 0.5
   },
   "route": "curved",
   "points": []
  },
  {
   "id": "e9",
   "type": "data",
   "from": {
    "id": "gold",
    "side": "e",
    "t": 0.5
   },
   "to": {
    "id": "genie",
    "side": "w",
    "t": 0.5
   },
   "route": "curved",
   "points": []
  },
  {
   "id": "e10",
   "type": "data",
   "from": {
    "id": "gold",
    "side": "e",
    "t": 0.5
   },
   "to": {
    "id": "sqlalert",
    "side": "w",
    "t": 0.5
   },
   "route": "curved",
   "points": []
  },
  {
   "id": "e11",
   "type": "data",
   "from": {
    "id": "alerts",
    "side": "e",
    "t": 0.5
   },
   "to": {
    "id": "dashinv",
    "side": "w",
    "t": 0.5
   },
   "route": "curved",
   "points": []
  },
  {
   "id": "e12",
   "type": "data",
   "from": {
    "id": "alerts",
    "side": "e",
    "t": 0.5
   },
   "to": {
    "id": "genie",
    "side": "w",
    "t": 0.5
   },
   "route": "curved",
   "points": []
  },
  {
   "id": "e13",
   "type": "reject",
   "from": {
    "id": "rejects",
    "side": "e",
    "t": 0.5
   },
   "to": {
    "id": "dashdata",
    "side": "w",
    "t": 0.5
   },
   "route": "curved",
   "points": [
    [
     667,
     332
    ]
   ]
  },
  {
   "id": "e14",
   "type": "policy",
   "from": {
    "id": "rowfilter",
    "side": "n",
    "t": 0.5
   },
   "to": {
    "id": "z_pipeline",
    "side": "s",
    "t": 0.8409
   },
   "route": "orthogonal",
   "points": [
    [
     550,
     400
    ]
   ],
   "match": [
    "rowfilter",
    "gold"
   ]
  },
  {
   "id": "e19",
   "type": "orch",
   "from": {
    "id": "ci",
    "side": "e",
    "t": 0.5
   },
   "to": {
    "id": "bundles",
    "side": "w",
    "t": 0.5
   },
   "route": "straight",
   "points": [],
   "label": {
    "text": "deploys",
    "dx": -27,
    "dy": -9
   }
  },
  {
   "id": "e20",
   "type": "data",
   "from": {
    "id": "eventlog",
    "side": "n",
    "t": 0.5
   },
   "to": {
    "id": "dashdata",
    "side": "s",
    "t": 0.3864
   },
   "route": "orthogonal",
   "points": [
    [
     795,
     502
    ]
   ]
  },
  {
   "id": "e2",
   "type": "orch",
   "from": {
    "id": "nightly",
    "side": "w",
    "t": 0.5
   },
   "to": {
    "id": "gen",
    "side": "w",
    "t": 0.5
   },
   "route": "orthogonal",
   "points": [
    [
     20,
     390
    ]
   ]
  },
  {
   "id": "e15",
   "type": "policy",
   "from": {
    "id": "mask",
    "side": "e",
    "t": 0.5
   },
   "to": {
    "x": 680,
    "y": 360
   },
   "route": "orthogonal",
   "points": [
    [
     680,
     410
    ]
   ]
  }
 ]
};
