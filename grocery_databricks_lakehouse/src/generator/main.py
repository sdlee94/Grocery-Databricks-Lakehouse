"""Write synthetic grocery source files into the landing volume, one folder per source.

Two modes:
  backfill:   --start-date/--days simulates that window (default 14 days from 2026-11-01).
  next batch: --next-days N simulates the N days after the latest POS file already landed.

Both replay the simulation from --start-date and write only files that have landed by the
last simulated day. Landed files are immutable: existing files are skipped, so a rerun after
a failure only fills in what is missing, and a late file appears in the run that reaches its
landing day.
"""

import argparse
import csv
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from generator import data
from generator.simulation import LandingFile, Simulation

PRODUCT_SCHEMA = pa.schema([
    ("sku", pa.string()),
    ("product_name", pa.string()),
    ("category", pa.string()),
    ("shelf_life_days", pa.int32()),
    ("unit_cost", pa.decimal128(10, 2)),
    ("unit_price", pa.decimal128(10, 2)),
    ("snapshot_date", pa.date32()),
])

STORE_SCHEMA = pa.schema([
    ("store_id", pa.string()),
    ("store_name", pa.string()),
    ("banner", pa.string()),
    ("city", pa.string()),
    ("province", pa.string()),
    ("store_size", pa.string()),
    ("snapshot_date", pa.date32()),
])

PARQUET_SCHEMAS = {"products": PRODUCT_SCHEMA, "stores": STORE_SCHEMA}

# Explicit columns so a day with no rows (e.g. no write-offs) still lands a header-only file.
CSV_COLUMNS = {
    "pos": ["transaction_id", "line_number", "store_id", "sku", "quantity", "unit_price", "sold_at"],
    "shipments": ["shipment_id", "line_number", "store_id", "sku", "quantity", "event_type",
                  "event_date", "ship_date", "received_date"],
    "deliveries": ["delivery_id", "store_id", "sku", "quantity", "delivered_date", "supplier"],
    "write_offs": ["store_id", "sku", "quantity", "reason", "write_off_date"],
    "cycle_counts": ["count_date", "store_id", "sku", "counted_qty", "count_type"],
}


def write_parquet(rows: list[dict], schema: pa.Schema, path: Path) -> None:
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), path)


def write_csv(rows: list[dict], columns: list[str], path: Path) -> None:
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def write_once(path: Path, write: Callable[[Path], None]) -> bool:
    """Write to a temp file, then rename, so readers never see a partial file.

    The temp name starts with '_' and ends in '.tmp', so it doesn't match the bronze
    '*.csv' / '*.parquet' filters. Returns False if the file already exists.
    """
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"_{path.name}.tmp")
    write(tmp)
    tmp.replace(path)
    return True


def write_landing_file(file: LandingFile, path: Path) -> None:
    folder = Path(file.path).parent.name
    if file.path.endswith(".parquet"):
        write_parquet(file.rows, PARQUET_SCHEMAS[folder], path)
    else:
        write_csv(file.rows, CSV_COLUMNS[folder], path)


def latest_pos_date(pos_dir: Path) -> date | None:
    """Latest business date among landed POS files named pos_<YYYY-MM-DD>_<store>.csv."""
    dates = [date.fromisoformat(p.name[4:14]) for p in pos_dir.glob("pos_*.csv")]
    return max(dates, default=None)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output-dir", required=True, help="e.g. /Volumes/grocery_dev/bronze/landing")
    parser.add_argument("--start-date", type=date.fromisoformat, default=date(2026, 11, 1),
                        help="first day of the simulation")
    parser.add_argument("--days", type=int, default=14, help="backfill length from --start-date")
    parser.add_argument("--next-days", type=int, default=0,
                        help="if > 0, generate this many days after the latest landed POS file instead of a backfill")
    parser.add_argument("--stores", type=int, default=25)
    parser.add_argument("--skus", type=int, default=200)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    out = Path(args.output_dir)

    if args.next_days > 0:
        latest = latest_pos_date(out / "pos")
        if latest is None:
            parser.error(f"--next-days needs existing POS files in {out / 'pos'}; run a backfill first")
        first_day, end_day = latest + timedelta(days=1), latest + timedelta(days=args.next_days)
    else:
        first_day, end_day = args.start_date, args.start_date + timedelta(days=args.days - 1)

    stores = data.build_stores(args.stores, args.seed)
    products = data.build_products(args.skus, args.seed)
    simulation = Simulation(stores, products, args.start_date, args.seed)

    written = skipped = 0
    for _, files in simulation.run(end_day):
        for file in files:
            if write_once(out / file.path, lambda p, file=file: write_landing_file(file, p)):
                written += 1
            else:
                skipped += 1

    print(f"Simulated {args.start_date} to {end_day}: wrote {written} files, skipped {skipped} existing, in {out}")
    for a in simulation.anomalies:
        if a["day"] >= first_day:
            print(f"  anomaly {a['day']} {a['anomaly']} {a['store_id']}: {a['detail']}")


if __name__ == "__main__":
    main()
