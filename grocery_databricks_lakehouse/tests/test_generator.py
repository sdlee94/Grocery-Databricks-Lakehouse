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

# Small slice so tests run fast; 10 days covers every seeded anomaly offset.
SLICE = ["--stores", "5", "--skus", "30", "--seed", "7"]
START = date(2026, 11, 1)
DAYS = 10


def generate(out: Path, *args: str) -> None:
    sys.argv = ["generate", "--output-dir", str(out), *SLICE, *args]
    main.main()


def read_tree(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def pos_rows(root: Path) -> list[dict]:
    rows = []
    for path in sorted((root / "pos").glob("pos_*.csv")):
        with path.open(newline="") as f:
            rows += [{**r, "file": path.name} for r in csv.DictReader(f)]
    return rows


@pytest.fixture()
def backfill(tmp_path: Path) -> Path:
    generate(tmp_path, "--days", str(DAYS))
    return tmp_path


def test_pos_skus_exist_in_product_master_except_seeded_unknown(backfill):
    product_skus = set(pq.read_table(backfill / "products" / "products.parquet").column("sku").to_pylist())
    unknown = {r["sku"] for r in pos_rows(backfill)} - product_skus
    assert unknown == {data.UNKNOWN_SKU}


def test_each_seeded_anomaly_appears_once(backfill):
    rows = pos_rows(backfill)

    assert sum(r["sku"] == data.UNKNOWN_SKU for r in rows) == 1

    line_counts = Counter((r["transaction_id"], r["line_number"]) for r in rows)
    duplicated_txns = {txn for (txn, _), n in line_counts.items() if n > 1}
    assert len(duplicated_txns) == 1

    files_per_day = Counter(p.name[4:14] for p in (backfill / "pos").glob("pos_*.csv"))
    missing_day = (START + timedelta(days=data.MISSING_STORE_DAY)).isoformat()
    assert files_per_day[missing_day] == 4
    assert all(n == 5 for day, n in files_per_day.items() if day != missing_day)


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


def test_rerun_never_rewrites_landed_files_and_leaves_no_temp_files(backfill):
    landed = backfill / "pos" / f"pos_{START.isoformat()}_S001.csv"
    landed.write_text("already ingested\n")

    generate(backfill, "--days", str(DAYS))

    assert landed.read_text() == "already ingested\n"
    assert not list(backfill.rglob("_*"))


def test_next_days_without_a_backfill_fails(tmp_path):
    with pytest.raises(SystemExit):
        generate(tmp_path, "--next-days", "1")


def test_unit_cost_is_decimal_10_2(backfill):
    schema = pq.read_schema(backfill / "products" / "products.parquet")
    assert schema.field("unit_cost").type == pa.decimal128(10, 2)
