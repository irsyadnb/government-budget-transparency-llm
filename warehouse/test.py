import duckdb
con = duckdb.connect("warehouse/apbd_prod.duckdb", read_only=True)
print("Rows in view:", con.execute("SELECT COUNT(*) FROM fact_apbd_v").fetchone()[0])
print("Latest year:",  con.execute("SELECT MAX(year) FROM fact_apbd_v").fetchone()[0])

