"""Write synthetic grocery source files into the landing volume, one folder per source.

Three modes:
  backfill:   --start-date/--days simulates that window (default 14 days from 2025-11-19).
  next batch: --next-days N simulates the N days after the last simulated day.
  catch-up:   --until-before DATE simulates every day after the last simulated day up to the day
              before DATE. The nightly job passes its run date, so it lands through yesterday and a
              missed night is filled in by the next run. Already up to date is not an error.

Each run saves the simulation's state to _state/ in the output folder after its files are
written, and a next batch resumes from the latest saved state instead of replaying from
--start-date, so its run time doesn't grow with history. Without usable state (a volume from
before state was saved, or different settings) it replays from --start-date once.

Only files that have landed by the last simulated day are written. Landed files are immutable:
existing files are skipped, so a rerun after a failure only fills in what is missing, and a late
file appears in the run that reaches its landing day.
"""

import argparse
import csv
import pickle
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from generator import data
from generator.simulation import LandingFile, Simulation

PRODUCT_SCHEMA = pa.schema(
    [
        ("sku", pa.string()),
        ("product_name", pa.string()),
        ("category", pa.string()),
        ("shelf_life_days", pa.int32()),
        ("unit_cost", pa.decimal128(10, 2)),
        ("unit_price", pa.decimal128(10, 2)),
        ("extract_date", pa.date32()),
    ]
)

STORE_SCHEMA = pa.schema(
    [
        ("store_id", pa.string()),
        ("store_name", pa.string()),
        ("banner", pa.string()),
        ("city", pa.string()),
        ("province", pa.string()),
        ("store_size", pa.string()),
        ("extract_date", pa.date32()),
    ]
)

PARQUET_SCHEMAS = {"products": PRODUCT_SCHEMA, "stores": STORE_SCHEMA}

# Saved simulation state, under the output folder. Bronze reads only the per-source folders.
STATE_DIR = "_state"
KEEP_STATES = 3  # older ones are deleted; deleting all of them forces a full replay on the next batch

# Explicit columns so a day with no rows (e.g. no write-offs) still lands a header-only file.
CSV_COLUMNS = {
    "pos": ["transaction_id", "line_number", "store_id", "sku", "quantity", "unit_price", "sold_at"],
    "shipments": [
        "shipment_id",
        "line_number",
        "store_id",
        "sku",
        "quantity",
        "event_type",
        "event_date",
        "ship_date",
        "received_date",
    ],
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


def land(simulation: Simulation, end_day: date, out: Path) -> tuple[int, int]:
    """Simulate up to end_day and write each new landing file. Returns (written, skipped)."""
    written = skipped = 0
    for _, files in simulation.run(end_day):
        for file in files:
            if write_once(out / file.path, lambda p, file=file: write_landing_file(file, p)):
                written += 1
            else:
                skipped += 1
    return written, skipped


def save_state(simulation: Simulation, state_dir: Path) -> None:
    """Save the simulation as simulation_<last simulated day>.pkl and keep the latest KEEP_STATES.

    Called after the run's files are written: if a run fails first, the next one resumes from the
    previous state and rewrites nothing that already landed.
    """
    last_day = simulation.next_day - timedelta(days=1)
    write_once(state_dir / f"simulation_{last_day}.pkl", lambda p: p.write_bytes(pickle.dumps(simulation)))
    for old in sorted(state_dir.glob("simulation_*.pkl"))[:-KEEP_STATES]:
        old.unlink()


def load_state(state_dir: Path, args: argparse.Namespace) -> Simulation | None:
    """The latest saved simulation, or None if there is none or it was run with different settings."""
    paths = sorted(state_dir.glob("simulation_*.pkl"))
    if not paths:
        return None
    simulation = pickle.loads(paths[-1].read_bytes())
    saved = (simulation.start, simulation.seed, len(simulation.stores), len(simulation.products))
    if saved != (args.start_date, args.seed, args.stores, args.skus):
        print(f"Ignoring {paths[-1].name}: saved with different settings {saved}")
        return None
    return simulation


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output-dir", required=True, help="e.g. /Volumes/grocery_dev/bronze/landing")
    parser.add_argument(
        "--start-date", type=date.fromisoformat, default=date(2025, 11, 19), help="first day of the simulation"
    )
    parser.add_argument("--days", type=int, default=14, help="backfill length from --start-date")
    parser.add_argument(
        "--next-days",
        type=int,
        default=0,
        help="if > 0, generate this many days after the latest landed POS file instead of a backfill",
    )
    parser.add_argument(
        "--until-before",
        type=lambda s: date.fromisoformat(s) if s else None,
        default=None,
        help="generate every day after the latest landed POS file up to the day before this date (YYYY-MM-DD)",
    )
    parser.add_argument("--stores", type=int, default=25)
    parser.add_argument("--skus", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if args.next_days > 0 and args.until_before:
        parser.error("use --next-days or --until-before, not both")

    out = Path(args.output_dir)
    state_dir = out / STATE_DIR

    def new_simulation() -> Simulation:
        stores = data.build_stores(args.stores, args.seed)
        products = data.build_products(args.skus, args.seed)
        return Simulation(stores, products, args.start_date, args.seed)

    if args.next_days > 0 or args.until_before:
        latest = latest_pos_date(out / "pos")
        if latest is None:
            parser.error(
                f"--next-days and --until-before need existing POS files in {out / 'pos'}; run a backfill first"
            )
        simulation = load_state(state_dir, args)
        if simulation is None:
            print(f"No usable saved state: replaying {args.start_date} to {latest}")
            simulation = new_simulation()
        if simulation.next_day <= latest:
            # Files landed past the saved state (e.g. by a run that saved none): catch up to them first.
            written, skipped = land(simulation, latest, out)
            print(f"Caught up to {latest}: wrote {written} missing files, skipped {skipped} existing")
        first_day = simulation.next_day
        if args.until_before:
            end_day = args.until_before - timedelta(days=1)
            if end_day < first_day:
                print(f"Already up to date: last simulated day is {first_day - timedelta(days=1)}")
                return
        else:
            end_day = first_day + timedelta(days=args.next_days - 1)
    else:
        simulation = new_simulation()
        first_day, end_day = args.start_date, args.start_date + timedelta(days=args.days - 1)

    written, skipped = land(simulation, end_day, out)
    save_state(simulation, state_dir)

    print(f"Simulated {first_day} to {end_day}: wrote {written} files, skipped {skipped} existing, in {out}")
    for a in simulation.anomalies:
        if a["day"] >= first_day:
            print(f"  anomaly {a['day']} {a['anomaly']} {a['store_id']}: {a['detail']}")


if __name__ == "__main__":
    main()
