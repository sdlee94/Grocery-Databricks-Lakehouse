"""Checks that policies.sql splits into the statements the apply_governance job runs."""

from importlib.resources import files

from governance.main import statements


def test_policies_split_into_whole_statements_for_the_catalog():
    sql = files("governance").joinpath("policies.sql").read_text()
    result = statements(sql, "grocery_test")
    assert [s.split()[0] for s in result] == ["CREATE", "INSERT", "CREATE", "CREATE", "ALTER", "ALTER", "ALTER"]
    assert all("${catalog}" not in s and "--" not in s for s in result)
    assert "grocery_test.governance.store_category_filter" in result[2]
