from sqlguard.validator import validate_sql
from sqlguard.whitelist import Whitelist

WL = Whitelist(
    table="fact_apbd_v",
    allowed_columns={
        "year","jenis","provinsi","region_level",
        "account_key","label_short","value_idr",
        "duplicate_collapsed","region_unstable","legacy_aggregate","flags_dq",
        "pulau","namapemda_std","account_depth","level1","level2a","level3a",
    },
    max_limit=5000,
    default_limit=1000,
)

def ok(sql: str) -> str:
    ok_, errs, norm = validate_sql(sql, WL)
    assert ok_, f"Expected OK, got errors: {errs}"
    return norm

def bad(sql: str, needle: str):
    ok_, errs, _ = validate_sql(sql, WL)
    assert not ok_, "Expected failure"
    assert any(needle in e for e in errs), f"Missing error containing: {needle}\nErrors: {errs}"

def test_allow_grouped_sum():
    norm = ok("""
        SELECT year, SUM(value_idr) AS total
        FROM fact_apbd_v
        WHERE year BETWEEN 2021 AND 2023 AND jenis = 'Realisasi'
        GROUP BY year
        ORDER BY year
    """)
    assert "LIMIT" in norm  # default LIMIT injected

def test_block_drop():
    bad("DROP TABLE dim_account", "Only SELECT")

def test_block_other_table():
    bad("SELECT * FROM dim_account", "Only table 'fact_apbd_v'")

def test_block_not_allowed_column():
    bad("SELECT foo FROM fact_apbd_v", "Columns not allowed")

def test_block_missing_group_by():
    bad("SELECT year, provinsi, SUM(value_idr) FROM fact_apbd_v GROUP BY year", "Columns not in GROUP BY")

def test_block_limit_cap():
    bad("SELECT SUM(value_idr) FROM fact_apbd_v LIMIT 999999", "LIMIT exceeds cap")
