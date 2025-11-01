# pip deps already in the image
import duckdb, pandas as pd
from pathlib import Path

DATA_DIR = Path("data_csv")
DB_PATH = Path("warehouse/apbd_prod.duckdb")

dim_account = pd.read_csv(DATA_DIR / "dim_account.csv")
dim_region  = pd.read_csv(DATA_DIR / "dim_region.csv")
fact_src    = pd.read_csv(DATA_DIR / "fact.csv")

# Surrogate keys for stable joins
dim_region = dim_region[["provinsi","namapemda_std","pulau","first_year_seen","last_year_seen"]].copy()
if "region_level" not in dim_region.columns:
    dim_region["region_level"] = dim_region["namapemda_std"].str.lower().str.startswith("provinsi ").map({True:"provinsi", False:"kabkota"})
dim_region = dim_region[["provinsi","namapemda_std","pulau","region_level","first_year_seen","last_year_seen"]]
dim_region = dim_region.reset_index(drop=True)
dim_region.insert(0, "id_region", dim_region.index + 1)

dim_account = dim_account[["level1","level2a","level3a","account_key","label_short","account_depth"]].copy()
dim_account = dim_account.reset_index(drop=True)
dim_account.insert(0, "id_account", dim_account.index + 1)

if DB_PATH.exists():
    DB_PATH.unlink()
con = duckdb.connect(str(DB_PATH))

con.execute("""CREATE TABLE dim_region(
  id_region INTEGER, provinsi TEXT, namapemda_std TEXT, pulau TEXT,
  region_level TEXT, first_year_seen INTEGER, last_year_seen INTEGER);""")
con.execute("""CREATE TABLE dim_account(
  id_account INTEGER, level1 TEXT, level2a TEXT, level3a TEXT,
  account_key TEXT, label_short TEXT, account_depth INTEGER);""")

con.register("tmp_r", dim_region);  con.execute("INSERT INTO dim_region SELECT * FROM tmp_r");  con.unregister("tmp_r")
con.register("tmp_a", dim_account); con.execute("INSERT INTO dim_account SELECT * FROM tmp_a"); con.unregister("tmp_a")

con.execute("CREATE TABLE raw_fact AS SELECT * FROM read_csv_auto(?, header=True);", [str(DATA_DIR / "fact.csv")])

con.execute("""
CREATE TABLE fact_apbd AS
SELECT 
  f.tahun AS year, f.jenis,
  dr.id_region, da.id_account,
  CAST(f.value_idr AS DOUBLE) AS value_idr,
  CAST(f.duplicate_collapsed AS BOOLEAN) AS duplicate_collapsed,
  CAST(f.region_unstable AS BOOLEAN) AS region_unstable,
  CAST(FALSE AS BOOLEAN) AS legacy_aggregate,
  COALESCE(NULLIF(CAST(f.flags_dq AS TEXT), ''), '') AS flags_dq
FROM raw_fact f
JOIN dim_region dr ON dr.provinsi = f.provinsi AND dr.namapemda_std = f.namapemda_std
JOIN dim_account da ON da.account_key = f.account_key;
""")

con.execute("""
CREATE OR REPLACE VIEW fact_apbd_v AS
SELECT 
  fa.year, fa.jenis, fa.value_idr, fa.duplicate_collapsed, fa.region_unstable, fa.legacy_aggregate, fa.flags_dq,
  r.provinsi, r.namapemda_std, r.pulau, r.region_level,
  a.account_key, a.account_depth, a.label_short, a.level1, a.level2a, a.level3a
FROM fact_apbd fa
JOIN dim_region r ON r.id_region = fa.id_region
JOIN dim_account a ON a.id_account = fa.id_account;
""")

latest = con.execute("SELECT MAX(year) FROM fact_apbd").fetchone()[0]
print({"ok": True, "duckdb": str(DB_PATH), "latest_year": latest})
con.close()
