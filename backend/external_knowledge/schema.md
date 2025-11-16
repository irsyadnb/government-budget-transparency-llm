# schema.md
# keywords: kolom, tabel, view, year, jenis, provinsi, kabkota, account_key, value_idr

## fact_apbd_v
| column | type |
|---|---|
| year | BIGINT |
| jenis | VARCHAR |
| value_idr | DOUBLE |
| duplicate_collapsed | BOOLEAN |
| region_unstable | BOOLEAN |
| legacy_aggregate | BOOLEAN |
| flags_dq | VARCHAR |
| provinsi | VARCHAR |
| namapemda_std | VARCHAR |
| pulau | VARCHAR |
| region_level | VARCHAR |
| account_key | VARCHAR |
| account_depth | INTEGER |
| label_short | VARCHAR |
| level1 | VARCHAR |
| level2a | VARCHAR |
| level3a | VARCHAR |