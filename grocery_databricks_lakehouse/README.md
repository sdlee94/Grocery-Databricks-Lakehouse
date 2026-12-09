# grocery_databricks_lakehouse

The Databricks bundle for the Northfield inventory lakehouse. See the [repository README](../README.md) for what it does and how to deploy a new target.

Day-to-day commands, run from this folder:

```bash
uv sync --dev                                  # install dependencies
uv run pytest                                  # generator and governance tests
databricks bundle validate                     # check the bundle (dev by default)
databricks bundle deploy                       # deploy to dev (CI does this on merge to main)
databricks bundle run generate_data --params next_days=1   # land the next day of files
databricks bundle run generate_data --params until_before=$(date +%F)   # land every day through yesterday
databricks bundle run grocery_etl              # refresh the pipeline
```
