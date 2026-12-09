"""Generator tests: plain Python against a temp folder, no Spark or workspace needed."""

import csv
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from generator import data, main
from generator.simulation import FIRST_OCCURRENCE, UNKNOWN_SKU, Simulation

# Small slice so tests run fast; the default 14-day backfill holds the first occurrence of every anomaly.
STORES, SKUS, SEED = 5, 30, 7
SLICE = ["--stores", str(STORES), "--skus", str(SKUS), "--seed", str(SEED)]
START = date(2025, 11, 19)
DAYS = 14


def generate(out: Path, *args: str) -> None:
    sys.argv = ["generate", "--output-dir", str(out), *SLICE, *args]
    main.main()


def simulated_anomalies(days: int) -> list[dict]:
    sim = Simulation(data.build_stores(STORES, SEED), data.build_products(SKUS, SEED), START, SEED)
    for _ in sim.run(START + timedelta(days=days - 1)):
        pass
    return sim.anomalies


def read_tree(root: Path) -> dict[str, bytes]:
    """Every landing file by relative path, excluding the saved simulation state."""
    return {
        str(p.relative_to(root)): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and main.STATE_DIR not in p.parts
    }


def read_csvs(root: Path, folder: str) -> list[dict]:
    rows = []
    for path in sorted((root / folder).glob("*.csv")):
        with path.open(newline="") as f:
            rows += [{**r, "file": path.name} for r in csv.DictReader(f)]
    return rows


def product_skus(root: Path) -> set[str]:
    return set(pq.read_table(root / "products").column("sku").to_pylist())


@pytest.fixture()
def backfill(tmp_path: Path) -> Path:
    generate(tmp_path, "--days", str(DAYS))
    return tmp_path


def test_every_source_lands(backfill):
    for folder in ["pos", "shipments", "deliveries", "write_offs", "cycle_counts", "products", "stores"]:
        assert list((backfill / folder).iterdir()), folder


def test_skus_exist_in_product_master_except_seeded_unknown(backfill):
    known = product_skus(backfill)
    assert {r["sku"] for r in read_csvs(backfill, "pos")} - known == {UNKNOWN_SKU}
    for folder in ["shipments", "deliveries", "write_offs", "cycle_counts"]:
        assert {r["sku"] for r in read_csvs(backfill, folder)} <= known, folder


def test_backfill_holds_one_of_each_anomaly(backfill):
    log = simulated_anomalies(DAYS)
    assert sorted(a["anomaly"] for a in log) == sorted(FIRST_OCCURRENCE)
    by_kind = {a["anomaly"]: a for a in log}
    pos = read_csvs(backfill, "pos")

    assert sum(r["sku"] == UNKNOWN_SKU for r in pos) == 1

    line_counts = Counter((r["transaction_id"], r["line_number"]) for r in pos)
    assert len({txn for (txn, _), n in line_counts.items() if n > 1}) == 1

    files_per_day = Counter(p.name[4:14] for p in (backfill / "pos").glob("pos_*.csv"))
    short_days = {a["day"].isoformat() for a in log if a["anomaly"] in ("missing_pos_file", "late_pos_file")}
    assert {day for day, n in files_per_day.items() if n == STORES - 1} == short_days
    assert all(n == STORES for day, n in files_per_day.items() if day not in short_days)

    partial = by_kind["partial_count"]
    category = partial["detail"].split(":")[0]
    in_category = sum(p["category"] == category for p in data.build_products(SKUS, SEED))
    counted = [
        r
        for r in read_csvs(backfill, "cycle_counts")
        if r["count_date"] == partial["day"].isoformat() and r["store_id"] == partial["store_id"]
    ]
    assert len(counted) < in_category


def test_late_file_and_out_of_order_shipment_land_in_the_next_batch(backfill):
    late = next(a for a in simulated_anomalies(DAYS) if a["anomaly"] == "late_pos_file")
    late_file = backfill / "pos" / f"pos_{late['day']}_{late['store_id']}.csv"
    assert not late_file.exists()

    generate(backfill, "--next-days", "1")

    assert late_file.exists()
    file_date = {
        (r["shipment_id"], r["line_number"], r["event_type"]): r["file"][10:20]
        for r in read_csvs(backfill, "shipments")
    }
    out_of_order = {
        sid
        for (sid, line, event), landed in file_date.items()
        if event == "RECEIVED" and landed < file_date[(sid, line, "SHIPPED")]
    }
    assert len(out_of_order) == 1


def test_every_received_event_matches_a_shipped_event(backfill):
    generate(backfill, "--next-days", "1")  # land the out-of-order SHIPPED events
    events = read_csvs(backfill, "shipments")
    shipped = {(r["shipment_id"], r["line_number"]): r for r in events if r["event_type"] == "SHIPPED"}
    received = [r for r in events if r["event_type"] == "RECEIVED"]
    assert received
    for r in received:
        s = shipped[(r["shipment_id"], r["line_number"])]
        assert (s["sku"], s["quantity"], s["ship_date"]) == (r["sku"], r["quantity"], r["ship_date"])
        assert r["ship_date"] < r["received_date"]


def test_cycle_counts_reconcile_with_recorded_movements(tmp_path):
    """Day-0 count + receipts - sales - write-offs = counted stock, except where an anomaly hid a sale."""
    days = DAYS + 3  # past the count on day 13, so late files and delivery batches up to it have landed
    generate(tmp_path, "--days", str(days))
    hidden_sales = {
        a["store_id"] for a in simulated_anomalies(days) if a["anomaly"] in ("unknown_sku", "missing_pos_file")
    }

    movements = []  # (store_id, sku, date, signed quantity)
    counts = []
    for r in read_csvs(tmp_path, "cycle_counts"):
        if r["count_type"] == "FULL":
            movements.append((r["store_id"], r["sku"], r["count_date"], int(r["counted_qty"])))
        else:
            counts.append(r)
    for r in read_csvs(tmp_path, "shipments"):
        if r["event_type"] == "RECEIVED":
            movements.append((r["store_id"], r["sku"], r["received_date"], int(r["quantity"])))
    for r in read_csvs(tmp_path, "deliveries"):
        movements.append((r["store_id"], r["sku"], r["delivered_date"], int(r["quantity"])))
    sales = {(r["transaction_id"], r["line_number"]): r for r in read_csvs(tmp_path, "pos")}  # drop resends
    for r in sales.values():
        movements.append((r["store_id"], r["sku"], r["sold_at"][:10], -int(r["quantity"])))
    for r in read_csvs(tmp_path, "write_offs"):
        movements.append((r["store_id"], r["sku"], r["write_off_date"], -int(r["quantity"])))

    checked = 0
    for c in counts:
        if c["store_id"] in hidden_sales or c["count_date"] > (START + timedelta(days=DAYS - 1)).isoformat():
            continue
        book = sum(
            q
            for store_id, sku, day, q in movements
            if (store_id, sku) == (c["store_id"], c["sku"]) and day <= c["count_date"]
        )
        assert book == int(c["counted_qty"]), c
        checked += 1
    assert checked > 0


def test_counted_stock_is_never_negative(backfill):
    assert all(int(r["counted_qty"]) >= 0 for r in read_csvs(backfill, "cycle_counts"))


def test_full_catalogue_has_realistic_fill_rate_and_waste():
    """At 2,000 SKUs some demand is lost to stock-outs, most is met, and expiry waste stays under 10% of sales."""
    sim = Simulation(data.build_stores(STORES, SEED), data.build_products(2000, SEED), START, SEED)
    for _ in sim.run(START + timedelta(days=55)):
        pass
    units = sim.units
    assert 0.92 <= units["sold"] / units["demanded"] <= 0.97
    assert units["expired"] / units["sold"] < 0.10


def test_product_extracts_change_one_cost_and_one_category(backfill):
    extracts = sorted((backfill / "products").glob("products_*.parquet"))
    assert len(extracts) == 2
    first, second = (pq.read_table(p).to_pylist() for p in extracts)
    for path, rows in zip(extracts, (first, second)):
        assert {r["extract_date"].isoformat() for r in rows} == {path.stem[9:]}
    changed = Counter(
        field
        for a, b in zip(first, second)
        for field in ("unit_cost", "category", "unit_price")
        if a[field] != b[field]
    )
    assert changed == {"unit_cost": 1, "category": 1}


def test_same_seed_produces_identical_files(tmp_path):
    generate(tmp_path / "a", "--days", str(DAYS))
    generate(tmp_path / "b", "--days", str(DAYS))
    assert read_tree(tmp_path / "a") == read_tree(tmp_path / "b")


def test_incremental_batches_match_one_longer_backfill(tmp_path):
    generate(tmp_path / "incremental", "--days", str(DAYS))
    generate(tmp_path / "incremental", "--next-days", "1")
    generate(tmp_path / "incremental", "--next-days", "2")
    generate(tmp_path / "backfill", "--days", str(DAYS + 3))
    assert read_tree(tmp_path / "incremental") == read_tree(tmp_path / "backfill")


def test_until_before_fills_every_missed_day_through_yesterday(tmp_path):
    generate(tmp_path / "catch_up", "--days", str(DAYS))
    run_date = START + timedelta(days=DAYS + 3)  # the run after two missed nights
    generate(tmp_path / "catch_up", "--until-before", run_date.isoformat())
    generate(tmp_path / "backfill", "--days", str(DAYS + 3))
    assert read_tree(tmp_path / "catch_up") == read_tree(tmp_path / "backfill")


def test_until_before_when_already_up_to_date_writes_nothing(backfill, capsys):
    before = read_tree(backfill)
    generate(backfill, "--until-before", (START + timedelta(days=DAYS)).isoformat())
    assert read_tree(backfill) == before
    assert "Already up to date" in capsys.readouterr().out


def test_empty_until_before_is_a_backfill(tmp_path):
    # The generate_data job passes until_before="" unless the nightly job sets it.
    generate(tmp_path / "empty", "--days", str(DAYS), "--until-before", "")
    generate(tmp_path / "plain", "--days", str(DAYS))
    assert read_tree(tmp_path / "empty") == read_tree(tmp_path / "plain")


def test_until_before_and_next_days_together_fail(backfill):
    with pytest.raises(SystemExit):
        generate(backfill, "--next-days", "1", "--until-before", "2026-01-01")


def test_rerun_never_rewrites_landed_files_and_leaves_no_temp_files(backfill):
    landed = backfill / "pos" / f"pos_{START.isoformat()}_S001.csv"
    landed.write_text("already ingested\n")

    generate(backfill, "--days", str(DAYS))

    assert landed.read_text() == "already ingested\n"
    assert not list(backfill.rglob("_*.tmp"))


def test_next_days_resumes_from_saved_state_without_replaying(backfill):
    # A replay would rewrite this deleted early file; resuming from saved state never revisits day 1.
    early = backfill / "pos" / f"pos_{START.isoformat()}_S001.csv"
    early.unlink()

    generate(backfill, "--next-days", "1")

    assert not early.exists()
    assert (backfill / "pos" / f"pos_{START + timedelta(days=DAYS)}_S001.csv").exists()


def test_next_days_without_saved_state_replays_once_then_saves_it(tmp_path):
    generate(tmp_path / "incremental", "--days", str(DAYS))
    for state in (tmp_path / "incremental" / main.STATE_DIR).iterdir():
        state.unlink()
    generate(tmp_path / "incremental", "--next-days", "2")
    generate(tmp_path / "backfill", "--days", str(DAYS + 2))

    assert read_tree(tmp_path / "incremental") == read_tree(tmp_path / "backfill")
    assert (tmp_path / "incremental" / main.STATE_DIR / f"simulation_{START + timedelta(days=DAYS + 1)}.pkl").exists()


def test_state_behind_the_landed_files_catches_up_before_the_next_day(tmp_path):
    generate(tmp_path / "incremental", "--days", str(DAYS))
    generate(tmp_path / "incremental", "--next-days", "1")
    (tmp_path / "incremental" / main.STATE_DIR / f"simulation_{START + timedelta(days=DAYS)}.pkl").unlink()
    generate(tmp_path / "incremental", "--next-days", "1")  # state says day 14; files reach day 15
    generate(tmp_path / "backfill", "--days", str(DAYS + 2))
    assert read_tree(tmp_path / "incremental") == read_tree(tmp_path / "backfill")


def test_only_the_latest_states_are_kept(backfill):
    for _ in range(main.KEEP_STATES + 1):
        generate(backfill, "--next-days", "1")
    assert len(list((backfill / main.STATE_DIR).glob("simulation_*.pkl"))) == main.KEEP_STATES


def test_state_saved_with_different_settings_is_ignored(backfill, capsys):
    sys.argv = [
        "generate",
        "--output-dir",
        str(backfill),
        "--stores",
        str(STORES),
        "--skus",
        str(SKUS + 1),
        "--seed",
        str(SEED),
        "--next-days",
        "1",
    ]
    main.main()
    assert "No usable saved state" in capsys.readouterr().out


def test_next_days_without_a_backfill_fails(tmp_path):
    with pytest.raises(SystemExit):
        generate(tmp_path, "--next-days", "1")


def test_parquet_types(backfill):
    schema = pq.read_schema(next((backfill / "products").glob("*.parquet")))
    assert schema.field("unit_cost").type == pa.decimal128(10, 2)
    assert schema.field("extract_date").type == pa.date32()
