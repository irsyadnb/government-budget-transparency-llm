#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# File: ./backend/warehouse/test_user_sql.py
#
# Fungsi:
# - Membuka DuckDB di ./warehouse/duckdb/apbd.duckdb
# - Menyediakan REPL sederhana untuk menguji query SQL (SELECT) buatan user
# - Membatasi hanya perintah SELECT/WITH/EXPLAIN untuk keamanan (read-only)
#
# Cara pakai (dari root project):
#   python ./backend/warehouse/test_user_sql.py
#
# Prasyarat:
#   - ingest_apbd_duckdb.py sudah dijalankan
#   - pip install duckdb

from pathlib import Path

import duckdb


def resolve_db_path():
    """
    Menentukan lokasi file DuckDB berdasarkan posisi file ini.

    ./backend/warehouse/test_user_sql.py
    naik 2 level → root project
    lalu:
      ./warehouse/duckdb/apbd.duckdb
    """
    this_file = Path(__file__).resolve()
    project_root = this_file.parents[1]
    duckdb_path = project_root / "warehouse" / "duckdb" / "apbd.duckdb"
    return project_root, duckdb_path


def print_intro():
    """
    Menampilkan panduan singkat cara pakai REPL SQL.
    """
    print("=== APBD DuckDB SQL playground (read-only) ===")
    print("Ketik query SELECT/WITH/EXPLAIN untuk dites.")
    print("Beberapa contoh:")
    print("  SELECT * FROM fact_apbd LIMIT 5;")
    print("  SELECT provinsi, SUM(value_idr) FROM fact_apbd")
    print("    WHERE tahun = 2015")
    print("    GROUP BY provinsi")
    print("    ORDER BY SUM(value_idr) DESC")
    print("    LIMIT 10;")
    print("")
    print("Perintah khusus:")
    print("  :tables   → daftar tabel")
    print("  :schema X → DESCRIBE X (contoh: :schema fact_apbd)")
    print("  :q        → keluar")
    print("")


def list_tables(con):
    """
    Menampilkan daftar tabel di database.
    """
    rows = con.execute("SHOW TABLES;").fetchall()
    print("=== Tabel yang tersedia ===")
    for (name,) in rows:
        print(f"- {name}")
    print("")


def describe_table(con, table_name: str):
    """
    Menampilkan schema untuk sebuah tabel.
    """
    try:
        rows = con.execute(f"DESCRIBE {table_name};").fetchall()
    except duckdb.CatalogException as e:
        print(f"Gagal DESCRIBE {table_name}: {e}")
        print("")
        return

    print(f"=== Schema {table_name} ===")
    # Kolom DESCRIBE: column_name, column_type, null, key, default, extra
    header = ["column_name", "column_type", "null", "key", "default", "extra"]
    _print_table(header, rows)
    print("")


def _print_table(headers, rows, max_rows: int = 50):
    """
    Cetak hasil query dalam bentuk tabel sederhana (ASCII).
    max_rows: batas jumlah baris yang ditampilkan.
    """
    if not rows:
        print("(hasil kosong)")
        return

    # Potong jika terlalu banyak baris
    truncated = False
    if len(rows) > max_rows:
        rows = rows[:max_rows]
        truncated = True

    # Hitung lebar kolom
    cols = len(headers)
    col_widths = [len(str(h)) for h in headers]
    for row in rows:
        for i in range(cols):
            val = "" if row[i] is None else str(row[i])
            if len(val) > col_widths[i]:
                col_widths[i] = len(val)

    # Helper format satu baris
    def fmt_row(cells):
        return " | ".join(str(c).ljust(col_widths[i]) for i, c in enumerate(cells))

    # Cetak header
    print(fmt_row(headers))
    print("-+-".join("-" * w for w in col_widths))

    # Cetak isi
    for row in rows:
        cells = ["" if v is None else v for v in row]
        print(fmt_row(cells))

    if truncated:
        print(f"(hasil dipotong ke {max_rows} baris)")


def handle_special_command(con, cmd: str) -> bool:
    """
    Menangani perintah khusus yang diawali ':'.
    Return True kalau perintah dikenali dan sudah ditangani.
    """
    if cmd == ":tables":
        list_tables(con)
        return True

    if cmd.startswith(":schema"):
        parts = cmd.split(maxsplit=1)
        if len(parts) < 2:
            print("Usage: :schema <nama_tabel>")
            print("")
            return True
        table_name = parts[1].strip()
        describe_table(con, table_name)
        return True

    return False


def repl(con):
    """
    REPL sederhana untuk menjalankan query SELECT dari user.
    """
    print_intro()

    while True:
        try:
            raw = input("SQL> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nKeluar.")
            break

        if not raw:
            continue

        # Keluar
        if raw.lower() in (":q", "quit", "exit"):
            print("Keluar.")
            break

        # Perintah khusus (diawali ':')
        if raw.startswith(":"):
            if not handle_special_command(con, raw):
                print(f"Perintah khusus tidak dikenal: {raw}")
                print("")
            continue

        # Batasi hanya SELECT/WITH/EXPLAIN supaya read-only
        lowered = raw.lstrip().lower()
        if not (lowered.startswith("select") or
                lowered.startswith("with") or
                lowered.startswith("explain")):
            print("Hanya query SELECT/WITH/EXPLAIN yang diizinkan di playground ini (read-only).")
            print("")
            continue

        try:
            res = con.execute(raw)
            # Jika query mengembalikan result set (SELECT, dll)
            if res.description is not None:
                headers = [d[0] for d in res.description]
                rows = res.fetchall()
                _print_table(headers, rows)
                print("")
            else:
                # Misalnya EXPLAIN tanpa result set
                print("(query dieksekusi tanpa hasil baris)")
                print("")
        except duckdb.Error as e:
            print(f"Error ketika menjalankan query:")
            print(f"  {e}")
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

    try:
        repl(con)
    finally:
        con.close()
        print("Koneksi DuckDB ditutup.")


if __name__ == "__main__":
    main()
