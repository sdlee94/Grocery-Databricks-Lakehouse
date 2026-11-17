"""Pytest configuration and shared fixtures.

The Spark session (Databricks Connect) is created lazily, only for tests that use the
`spark` fixture, so pure-Python tests such as the generator's run without a workspace.
"""

import csv
import json
import os
import pathlib
import sys

import pytest


def _enable_fallback_compute():
    """Use serverless compute if no cluster or serverless compute is configured."""
    from databricks.sdk import WorkspaceClient

    conf = WorkspaceClient().config
    if conf.serverless_compute_id or conf.cluster_id or os.environ.get("SPARK_REMOTE"):
        return
    print("no compute specified, falling back to serverless compute", file=sys.stderr)
    os.environ["DATABRICKS_SERVERLESS_COMPUTE_ID"] = "auto"


@pytest.fixture(scope="session")
def spark():
    """Databricks Connect SparkSession, created on first use.

    Minimal example:
        def test_uses_spark(spark):
            df = spark.createDataFrame([(1,)], ["x"])
            assert df.count() == 1
    """
    from databricks.connect import DatabricksSession

    _enable_fallback_compute()
    builder = DatabricksSession.builder
    if hasattr(builder, "validateSession"):  # DB Connect 15+: check version compatibility with the remote
        builder = builder.validateSession()
    return builder.getOrCreate()


@pytest.fixture()
def load_fixture(spark):
    """Callable that loads a JSON or CSV file from fixtures/ into a DataFrame.

    Example:
        def test_using_fixture(load_fixture):
            data = load_fixture("my_data.json")
            assert data.count() >= 1
    """

    def _loader(filename: str):
        path = pathlib.Path(__file__).parent.parent / "fixtures" / filename
        suffix = path.suffix.lower()
        if suffix == ".json":
            return spark.createDataFrame(json.loads(path.read_text()))
        if suffix == ".csv":
            with path.open(newline="") as f:
                return spark.createDataFrame(list(csv.DictReader(f)))
        raise ValueError(f"Unsupported fixture type for: {filename}")

    return _loader
