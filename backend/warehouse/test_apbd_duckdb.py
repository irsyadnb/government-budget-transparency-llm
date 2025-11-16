#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# File: ./backend/warehouse/test_apbd_duckdb.py
#
# Fungsi:
# - Membuka DuckDB di ./warehouse/duckdb/apbd.duckdb
# - Mengecek:
#     1) Apakah tabel fact_apbd, dim_account, dim_region ada
#     2) Berapa jumlah baris di masing-masing tabel
#     3) Contoh query agregasi sederhana
#     4) Contoh join fact_apbd ↔ dim_account
#
# Cara pakai (dari root project):
#   python ./backend/warehouse/test_apbd_duckdb.py
#
# Prasyarat:
#   - ingest_apbd_duckdb.py sudah dijalankan
#   - pip install duckdb

from pathlib import Path

import duckdb


def resolve_db_path():
    """
    Menentukan lokasi file DuckDB berdasarkan posisi file ini.

    ./backend/warehouse/test_apbd_duckdb.py
    naik 2 level → root project
    lalu:
      ./warehouse/duckdb/apbd.duckdb
    """
    this_file = Path(__file__).resolve()
    project_root = this_file.parents[1]
    duckdb_path = project_root / "warehouse" / "duckdb" / "apbd.duckdb"
    return project_root, duckdb_path


def check_tables(con):
    """
    Mengecek apakah tabel-tabel utama ada di database.
    """
    print("=== Cek keberadaan tabel ===")
    tables = [r[0] for r in con.execute("SHOW TABLES;").fetchall()]
    for name in ("fact_apbd", "dim_account", "dim_region"):
        status = "ADA" if name in tables else "TIDAK ADA"
        print(f"- {name}: {status}")
    print("")


def row_counts(con):
    """
    Menampilkan jumlah baris di setiap tabel utama.
    """
    print("=== Jumlah baris per tabel ===")
    for tbl in ("fact_apbd", "dim_account", "dim_region"):
        try:
            cnt = con.execute(f"SELECT COUNT(*) FROM {tbl};").fetchone()[0]
            print(f"- {tbl}: {cnt} baris")
        except duckdb.CatalogException:
            print(f"- {tbl}: (tabel tidak ditemukan)")
    print("")


def sample_rows(con):
    """
    Menampilkan beberapa baris contoh dari setiap tabel
    untuk memastikan nilai terlihat wajar.
    """
    def print_sample(table_name, limit=5):
        print(f"=== Contoh baris dari {table_name} (max {limit}) ===")
        try:
            rows = con.execute(f"SELECT * FROM {table_name} LIMIT {limit};").fetchall()
            cols = [d[0] for d in con.description]
            print("Kolom:", ", ".join(cols))
            for r in rows:
                print(r)
        except duckdb.CatalogException:
            print(f"(tabel {table_name} tidak ditemukan)")
        print("")

    print_sample("fact_apbd", limit=5)
    print_sample("dim_account", limit=5)
    print_sample("dim_region", limit=5)


def simple_aggregates(con):
    """
    Beberapa agregasi dasar untuk sanity check:
    - min/max tahun
    - distribusi pulau
    - contoh agregasi nilai per provinsi
    """
    print("=== Agregasi dasar fact_apbd ===")

    # Min / max tahun
    try:
        min_year, max_year = con.execute(
            "SELECT MIN(tahun), MAX(tahun) FROM fact_apbd;"
        ).fetchone()
        print(f"- Rentang tahun di fact_apbd: {min_year} .. {max_year}")
    except duckdb.CatalogException:
        print("- fact_apbd tidak ditemukan, lewati agregasi dasar.")
        print("")
        return

    # Distribusi pulau
    print("\n- Distribusi baris per pulau (TOP 10):")
    rows = con.execute("""
        SELECT pulau, COUNT(*) AS n_rows
        FROM fact_apbd
        GROUP BY pulau
        ORDER BY n_rows DESC
        LIMIT 10;
    """).fetchall()
    for r in rows:
        print(f"  {r[0]}: {r[1]} baris")

    # Contoh agregasi nilai per provinsi untuk satu tahun (misal tahun minimum)
    print("\n- Contoh total value_idr per provinsi untuk tahun minimum:")
    rows = con.execute("""
        SELECT
            provinsi,
            SUM(value_idr) AS total_value
        FROM fact_apbd
        WHERE tahun = (
            SELECT MIN(tahun) FROM fact_apbd
        )
        GROUP BY provinsi
        ORDER BY total_value DESC
        LIMIT 5;
    """).fetchall()
    for r in rows:
        print(f"  {r[0]}: {r[1]} (value_idr)")

    print("")


def join_sanity_checks(con):
    """
    Cek join antara fact_apbd dan dimensi:
    - fact_apbd ↔ dim_account (account_key)
    - fact_apbd ↔ dim_region (provinsi, namapemda_std)
    """
    print("=== Sanity check join dimensi ===")

    # Join ke dim_account
    try:
        fact_count = con.execute("SELECT COUNT(*) FROM fact_apbd;").fetchone()[0]
        join_acc_count = con.execute("""
            SELECT COUNT(*)
            FROM fact_apbd f
            JOIN dim_account a
              ON f.account_key = a.account_key;
        """).fetchone()[0]
        print(f"- fact_apbd total baris         : {fact_count}")
        print(f"- fact_apbd join dim_account    : {join_acc_count} baris")
        if join_acc_count < fact_count:
            print("  (catatan: ada baris fact_apbd dengan account_key yang tidak ada di dim_account)")
    except duckdb.CatalogException as e:
        print(f"- Gagal cek join dim_account: {e}")

    # Join ke dim_region
    try:
        join_reg_count = con.execute("""
            SELECT COUNT(*)
            FROM fact_apbd f
            JOIN dim_region r
              ON f.provinsi = r.provinsi
             AND f.namapemda_std = r.namapemda_std;
        """).fetchone()[0]
        print(f"- fact_apbd join dim_region     : {join_reg_count} baris")
    except duckdb.CatalogException as e:
        print(f"- Gagal cek join dim_region: {e}")

    print("")


def main():
    project_root, duckdb_path = resolve_db_path()
    print("Root project :", project_root)
    print("DuckDB path  :", duckdb_path)

    if not duckdb_path.exists():
        raise FileNotFoundError(
            f"Database DuckDB tidak ditemukan: {duckdb_path}\n"
            "Jalankan dulu ingest_apbd_duckdb.py untuk membuatnya."
        )

    con = duckdb.connect(str(duckdb_path))

    check_tables(con)
    row_counts(con)
    sample_rows(con)
    simple_aggregates(con)
    join_sanity_checks(con)

    con.close()
    print("Selesai sanity test DuckDB.")


if __name__ == "__main__":
    main()
