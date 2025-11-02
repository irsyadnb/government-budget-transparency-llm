import duckdb
from pathlib import Path

DB = "warehouse/apbd_prod.duckdb"
OUT = Path("knowledge"); OUT.mkdir(exist_ok=True)

con = duckdb.connect(DB, read_only=True)

# schema.md
cols = con.execute("DESCRIBE fact_apbd_v").fetchall()
schema = ["# schema.md", "", "## fact_apbd_v", "| column | type |", "|---|---|"]
for name, dtype, *_ in cols:
    schema.append(f"| {name} | {dtype} |")
(OUT/"schema.md").write_text("\n".join(schema), encoding="utf-8")

# accounts.md
acc = con.execute("""
  SELECT account_depth, account_key, label_short, level1, level2a, level3a
  FROM dim_account ORDER BY account_depth, account_key
""").fetchall()
acc_md = ["# accounts.md", "", "| depth | account_key | label_short | level1 | level2a | level3a |", "|---:|---|---|---|---|---|"]
for d,a,label,l1,l2,l3 in acc:
    acc_md.append(f"| {d} | {a or ''} | {label or ''} | {l1 or ''} | {l2 or ''} | {l3 or ''} |")
(OUT/"accounts.md").write_text("\n".join(acc_md), encoding="utf-8")

# regions.md
regs = con.execute("""
  SELECT DISTINCT provinsi, region_level FROM dim_region ORDER BY provinsi
""").fetchall()
reg_md = ["# regions.md", "", "| provinsi | region_level |", "|---|---|"] + [f"| {p} | {lvl} |" for p,lvl in regs]
(OUT/"regions.md").write_text("\n".join(reg_md), encoding="utf-8")

# viz policy
(OUT/"viz_policy.md").write_text("""\
IF has_year_range AND single_measure -> line; x=year; y=SUM(value_idr)
IF compare_regions AND single_year   -> bar-horizontal; dim=provinsi; metric=SUM(value_idr); topN=10
IF compare_anggaran_vs_realisasi     -> grouped-bar; pivot=jenis in ('Anggaran','Realisasi')
IF composition_one_region_one_year   -> stacked-bar; dim=account_key where account_depth>=2; option=percent
IF many_categories_many_years        -> heatmap; axes=account_key x year; metric=SUM(value_idr); topK=15
""", encoding="utf-8")

# dq policy
(OUT/"dq_policy.md").write_text("""\
If legacy_aggregate is TRUE on selected years, show warning.
If region_unstable is TRUE on time series, suggest consolidate or filter.
If duplicate_collapsed is TRUE, annotate totals include deduplicated entries.
""", encoding="utf-8")

con.close()
print("Knowledge exported to /knowledge")
