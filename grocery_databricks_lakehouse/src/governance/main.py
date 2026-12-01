"""Apply policies.sql (access map, row filter and column mask functions, cost tags) to a catalog.

Runs as a job before the pipeline, because gold tables reference these functions. Every statement
is idempotent. A tag on a table the pipeline hasn't created yet is skipped and applied on the next run.
"""

import argparse
from importlib.resources import files


def statements(sql: str, catalog: str) -> list[str]:
    """Substitute ${catalog}, drop full-line comments and split on semicolons."""
    sql = sql.replace("${catalog}", catalog)
    sql = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
    return [s.strip() for s in sql.split(";") if s.strip()]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", required=True, help="e.g. grocery_dev")
    args = parser.parse_args()

    # Imported here so the tests don't need Spark.
    from pyspark.errors import AnalysisException
    from pyspark.sql import SparkSession

    spark = SparkSession.builder.getOrCreate()
    for statement in statements(files("governance").joinpath("policies.sql").read_text(), args.catalog):
        try:
            spark.sql(statement)
        except AnalysisException as e:
            if statement.startswith("ALTER") and "TABLE_OR_VIEW_NOT_FOUND" in str(e):
                print(f"Skipped until the pipeline creates the table: {statement}")
                continue
            raise
        print(f"Applied: {statement.splitlines()[0]}")


if __name__ == "__main__":
    main()
