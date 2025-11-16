#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# File: ./backend/warehouse/ingest_apbd_duckdb.py
#
# Fungsi:
# - Membaca fact.csv, dim_account.csv, dim_region.csv dari ./warehouse/csv/
# - Membuat DuckDB di ./warehouse/duckdb/apbd.duckdb
# - Membuat tabel:
#     - fact_apbd
#     - dim_account
#     - dim_region
# - Mengisi tabel-tabel tersebut dari CSV
#
# Cara pakai (dari root project):
#   python ./backend/warehouse/ingest_apbd_duckdb.py
#
# Prasyarat:
#   pip install duckdb
#
# Struktur direktori yang diasumsikan:
#   ./warehouse/
#       csv/
#           fact.csv
#           dim_account.csv
#           dim_region.csv
#       duckdb/
#           apbd.duckdb      <-- akan dibuat otomatis jika belum ada
#
# Script ini menggunakan path relatif terhadap lokasi file Python ini,
# jadi tetap aman dijalankan dari direktori manapun.

import os
from pathlib import Path

import duckdb


def resolve_paths():
    """
    Menentukan lokasi direktori CSV dan file DuckDB berdasarkan posisi file ini.

    ./backend/warehouse/ingest_apbd_duckdb.py
    naik 2 level → root project
    lalu:
      - CSV  : ./warehouse/csv/
      - Duck : ./warehouse/duckdb/apbd.duckdb
    """
    this_file = Path(__file__).resolve()
    project_root = this_file.parents[1]

    csv_dir = project_root / "warehouse" / "csv"
    duckdb_dir = project_root / "warehouse" / "duckdb"
    duckdb_path = duckdb_dir / "apbd.duckdb"

    return project_root, csv_dir, duckdb_dir, duckdb_path


def ensure_dirs(duckdb_dir: Path):
    """
    Membuat direktori output DuckDB jika belum ada.
    """
    duckdb_dir.mkdir(parents=True, exist_ok=True)


def ingest(csv_dir: Path, duckdb_path: Path):
    """
    Proses utama:
    - Konek ke DuckDB
    - Buat/mengganti tabel dari CSV menggunakan read_csv_auto + CAST eksplisit.
    """
    print("=== Ingest APBD CSV ke DuckDB ===")
    print(f"CSV directory : {csv_dir}")
    print(f"DuckDB path   : {duckdb_path}")

    # Pastikan file CSV ada
    fact_csv = csv_dir / "fact.csv"
    dim_account_csv = csv_dir / "dim_account.csv"
    dim_region_csv = csv_dir / "dim_region.csv"

    for p in [fact_csv, dim_account_csv, dim_region_csv]:
        if not p.exists():
            raise FileNotFoundError(f"CSV tidak ditemukan: {p}")

    # Koneksi ke DuckDB (file akan dibuat jika belum ada)
    con = duckdb.connect(str(duckdb_path))

    # ---------------------------------------------------------------------
    # 1) fact_apbd
    # ---------------------------------------------------------------------
    print("Membangun tabel fact_apbd dari fact.csv ...")
    con.execute(f"""
        CREATE OR REPLACE TABLE fact_apbd AS
        SELECT
            CAST(tahun AS INTEGER)                 AS tahun,
            CAST(jenis AS VARCHAR)                 AS jenis,
            CAST(provinsi AS VARCHAR)              AS provinsi,
            CAST(namapemda_std AS VARCHAR)         AS namapemda_std,
            CAST(pulau AS VARCHAR)                 AS pulau,
            CAST(account_key AS VARCHAR)           AS account_key,
            CAST(value_idr AS BIGINT)              AS value_idr,
            CAST(row_count AS INTEGER)             AS row_count,
            CAST(duplicate_collapsed AS BOOLEAN)   AS duplicate_collapsed,
            CAST(account_granularity AS VARCHAR)   AS account_granularity,
            CAST(region_level AS VARCHAR)          AS region_level,
            CAST(first_year_seen AS INTEGER)       AS first_year_seen,
            CAST(region_unstable AS BOOLEAN)       AS region_unstable,
            CAST(flags_dq AS VARCHAR)              AS flags_dq
        FROM read_csv_auto(
            '{fact_csv.as_posix()}',
            HEADER=TRUE
        );
    """)

    # ---------------------------------------------------------------------
    # 2) dim_account
    # ---------------------------------------------------------------------
    print("Membangun tabel dim_account dari dim_account.csv ...")
    con.execute(f"""
        CREATE OR REPLACE TABLE dim_account AS
        SELECT
            CAST(level1 AS VARCHAR)        AS level1,
            CAST(level2a AS VARCHAR)       AS level2a,
            CAST(level3a AS VARCHAR)       AS level3a,
            CAST(account_key AS VARCHAR)   AS account_key,
            CAST(label_short AS VARCHAR)   AS label_short,
            CAST(account_depth AS INTEGER) AS account_depth
        FROM read_csv_auto(
            '{dim_account_csv.as_posix()}',
            HEADER=TRUE
        );
    """)

    # ---------------------------------------------------------------------
    # 3) dim_region
    # ---------------------------------------------------------------------
    print("Membangun tabel dim_region dari dim_region.csv ...")
    con.execute(f"""
        CREATE OR REPLACE TABLE dim_region AS
        SELECT
            CAST(provinsi AS VARCHAR)          AS provinsi,
            CAST(namapemda_std AS VARCHAR)     AS namapemda_std,
            CAST(first_year_seen AS INTEGER)   AS first_year_seen,
            CAST(last_year_seen AS INTEGER)    AS last_year_seen,
            CAST(pulau AS VARCHAR)             AS pulau
        FROM read_csv_auto(
            '{dim_region_csv.as_posix()}',
            HEADER=TRUE
        );
    """)

    # ---------------------------------------------------------------------
    # 4) (Opsional) Index sederhana untuk join yang sering dipakai
    #    DuckDB sudah cepat tanpa index, tapi ini bisa membantu beberapa workload.
    # ---------------------------------------------------------------------
    print("Membuat index dasar (opsional) ...")
    con.execute("CREATE INDEX IF NOT EXISTS idx_fact_account ON fact_apbd(account_key);")
    con.execute("CREATE INDEX IF NOT EXISTS idx_fact_region ON fact_apbd(provinsi, namapemda_std);")
    con.execute("CREATE INDEX IF NOT EXISTS idx_dim_account_key ON dim_account(account_key);")
    con.execute("CREATE INDEX IF NOT EXISTS idx_dim_region_key ON dim_region(provinsi, namapemda_std);")

    # ---------------------------------------------------------------------
    # 5) Ringkasan row count
    # ---------------------------------------------------------------------
    print("\nRingkasan jumlah baris:")
    for tbl in ("fact_apbd", "dim_account", "dim_region"):
        cnt = con.execute(f"SELECT COUNT(*) FROM {tbl};").fetchone()[0]
        print(f"- {tbl}: {cnt} baris")

    con.close()
    print("\nSelesai ingest ke DuckDB.")


def main():
    _, csv_dir, duckdb_dir, duckdb_path = resolve_paths()
    ensure_dirs(duckdb_dir)
    ingest(csv_dir, duckdb_path)


if __name__ == "__main__":
    main()
