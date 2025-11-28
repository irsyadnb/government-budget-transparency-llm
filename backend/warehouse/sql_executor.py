# ./backend/warehouse/sql_executor.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# File: ./backend/warehouse/sql_executor.py
#
# Fungsi:
# - Memvalidasi dan mengeksekusi 1..N kueri SELECT DuckDB secara aman.
# - Jika ada kueri yang gagal (error) atau mengembalikan 0 baris:
#     → LLM (Gemini) dieksekusi untuk mengevaluasi dan mengusulkan kueri perbaikan.
# - Hasil:
#     execute()                → hanya eksekusi, tanpa LLM.
#     execute_with_llm_repair → eksekusi + evaluasi + kueri perbaikan (jika ada).
#
# Prasyarat:
#   pip install duckdb sqlglot google-genai python-dotenv
#   dan set:
#     GOOGLE_API_KEY atau GEMINI_API_KEY di environment / .env

import os
from typing import Any, Dict, List, Union
import json
import re

import duckdb
import sqlglot
from sqlglot import exp
from dotenv import load_dotenv
from google import genai

# -------------------------------------------------------------------
# Validator: hanya SELECT tunggal yang read-only
# -------------------------------------------------------------------

UNSAFE_STATEMENT_TYPES = {
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Create,
    exp.Alter,
    exp.Drop,
    exp.Merge,
    exp.Grant,
    exp.Revoke,
    exp.Transaction,
    exp.Use,
    exp.Set,        # SET / PRAGMA dsb.
    exp.Analyze,
}


class UnsafeQueryError(Exception):
    """Error untuk kueri yang tidak read-only/SELECT tunggal."""
    pass


def _has_forbidden_tokens(raw_sql: str) -> List[str]:
    """
    Screening cepat pola-pola yang jelas berbahaya.
    """
    forbidden: List[str] = []

    # Komentar inline bisa dipakai menyembunyikan injeksi
    if "--" in raw_sql or "/*" in raw_sql or "*/" in raw_sql:
        forbidden.append("comments")

    # Disallow statement terminator di tengah (stacked statements)
    stripped = raw_sql.strip()
    if ";" in stripped.rstrip(";"):
        # Trailing ";" di akhir masih boleh, yang di tengah tidak.
        forbidden.append("multiple statements via ';'")

    # exec/call (stored procedures)
    lowered = raw_sql.lower()
    if re.search(r"\bexec\b", lowered):
        forbidden.append("EXEC")
    if re.search(r"\bcall\b", lowered):
        forbidden.append("CALL")

    return forbidden


def validate_read_only_select(raw_sql: str) -> str:
    """
    Pastikan 'raw_sql' adalah *satu* SELECT read-only yang aman.

    Raise UnsafeQueryError jika:
      - ada token berbahaya (komentar, stacked statement, exec/call),
      - mengandung lebih dari satu statement,
      - root statement bukan SELECT/WITH...SELECT,
      - ada ekspresi DDL/DML di dalam tree.

    Return:
      - SQL ternormalisasi (string) yang akan dieksekusi di DuckDB.
    """

    # 0. Cek pola kasar
    tokens = _has_forbidden_tokens(raw_sql)
    if tokens:
        raise UnsafeQueryError(f"Forbidden constructs detected: {', '.join(tokens)}")

    # 1. Parse dengan sqlglot
    try:
        parsed = sqlglot.parse(raw_sql, read="duckdb")
    except sqlglot.errors.ParseError as e:
        raise UnsafeQueryError(f"SQL parse error: {e}") from e

    # 2. Harus persis 1 statement
    if len(parsed) != 1:
        raise UnsafeQueryError("Exactly one SQL statement is required.")

    root = parsed[0]

    # 3. Root harus SELECT (atau WITH ... SELECT)
    main = root
    if isinstance(root, exp.With):
        main = root.this

    if not isinstance(main, exp.Select):
        raise UnsafeQueryError("Only read-only SELECT queries are allowed.")

    # 4. Cek tree untuk statement unsafe
    for node in root.walk():
        if isinstance(node, tuple(UNSAFE_STATEMENT_TYPES)):
            raise UnsafeQueryError(f"Non read-only statement detected: {type(node).__name__}")

    # 5. Opsional: blokir fungsi tertentu
    for func in root.find_all(exp.Func):
        name = func.name.lower() if func.name else ""
        if name in {"pragma"}:
            raise UnsafeQueryError(f"Forbidden function: {name}")

    # 6. Normalisasi SQL
    normalized_sql = root.sql(dialect="duckdb")
    return normalized_sql


# -------------------------------------------------------------------
# Eksekusi multi-query + hasil terstruktur
# -------------------------------------------------------------------

def _execute_single(con: duckdb.DuckDBPyConnection, raw_sql: str) -> Dict[str, Any]:
    """
    Eksekusi satu kueri:
      - validasi,
      - jalankan di DuckDB,
      - kembalikan dict:

        {
          "raw_sql": ...,
          "validated_sql": ... atau None,
          "rows": [...],
          "cols": [...],
          "row_count": int,
          "error": str atau None,
        }
    """
    result: Dict[str, Any] = {
        "raw_sql": raw_sql,
        "validated_sql": None,
        "rows": [],
        "cols": [],
        "row_count": 0,
        "error": None,
    }

    try:
        safe_sql = validate_read_only_select(raw_sql)
        result["validated_sql"] = safe_sql

        rows = con.execute(safe_sql).fetchall()
        cols = [d[0] for d in con.description] if con.description else []

        result["rows"] = rows
        result["cols"] = cols
        result["row_count"] = len(rows)

    except UnsafeQueryError as e:
        result["error"] = f"UnsafeQueryError: {e}"
    except duckdb.Error as e:
        # Semua error engine DuckDB (CatalogException, BinderException, dsb.)
        result["error"] = f"DuckDBError: {e}"
    except Exception as e:
        result["error"] = f"UnexpectedError: {e}"

    return result


def execute(
    con: duckdb.DuckDBPyConnection,
    queries: Union[str, List[str]],
) -> Dict[str, Dict[str, Any]]:
    """
    Eksekusi 1..N kueri SELECT secara aman.

    Parameter:
      - con     : koneksi DuckDB.
      - queries : string tunggal "SELECT ..." atau list of string.

    Return:
      {
        "0": {result untuk query ke-0},
        "1": {result untuk query ke-1},
        ...
      }

    Tiap result:
      {
        "raw_sql": str,
        "validated_sql": str|None,
        "rows": list[tuple],
        "cols": list[str],
        "row_count": int,
        "error": str|None,
      }
    """
    if isinstance(queries, str):
        query_list = [queries]
    else:
        query_list = list(queries)

    results: Dict[str, Dict[str, Any]] = {}

    for idx, raw_sql in enumerate(query_list):
        res = _execute_single(con, raw_sql)
        print(f"\n=== SQL EXECUTOR: Query #{idx} ===")
        print("RAW :", res["raw_sql"])
        print("SAFE:", res["validated_sql"])
        if res["error"]:
            print("ERROR:", res["error"])
        else:
            print("Kolom    :", ", ".join(res["cols"]))
            print("Row count:", res["row_count"])
        results[str(idx)] = res

    print("")  # newline terakhir
    return results


# -------------------------------------------------------------------
# LLM evaluator untuk kueri yang GAGAL / kosong
# -------------------------------------------------------------------

def _rows_to_markdown_sample(rows, cols, max_rows: int = 8) -> str:
    """
    Mengubah sampel baris menjadi tabel markdown sederhana untuk dikirim ke LLM.
    """
    if not rows:
        return "_(tidak ada data)_"

    if not cols:
        first = rows[0]
        num_cols = len(first) if first is not None else 0
        if num_cols == 0:
            return "_(tidak ada data)_"
        cols = [f"col_{i+1}" for i in range(num_cols)]

    sample = rows[:max_rows]

    header = "| " + " | ".join(cols) + " |"
    sep = "| " + " | ".join(["---"] * len(cols)) + " |"

    lines: List[str] = []
    for r in sample:
        vals = [str(v).replace("|", "\\|") for v in r]
        lines.append("| " + " | ".join(vals) + " |")

    return "\n".join([header, sep] + lines)


class SQLFailureLLM:
    """
    LLM untuk mengevaluasi kueri yang gagal / kosong dan mengusulkan kueri perbaikan.

    - Input:
      - selection JSON (hasil account_selector),
      - planner_output JSON (hasil SQLPlanner),
      - execution_results (hasil execute()).

    - Output (dict JSON):
      {
        "should_retry": bool,
        "fixed_sql": [ "SELECT ...", ... ],
        "notes": "..."
      }
    """

    def __init__(self, model_name: str = "gemini-2.5-flash-lite"):
        load_dotenv()
        api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError(
                "GOOGLE_API_KEY atau GEMINI_API_KEY tidak ditemukan di environment/.env."
            )
        self.client = genai.Client(api_key=api_key)
        self.model_name = model_name

    @staticmethod
    def _extract_json(raw_text: str) -> Dict[str, Any]:
        """
        Ambil objek JSON dari teks respons LLM.
        """
        text = raw_text.strip()

        if text.startswith("```"):
            text = re.sub(r"^```[a-zA-Z0-9_+-]*", "", text).strip()
            if text.endswith("```"):
                text = text[:-3].strip()

        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise ValueError(f"Tidak ditemukan JSON valid dalam respons LLM: {text!r}")

        json_str = text[start : end + 1]
        return json.loads(json_str)

    def _build_prompt(
        self,
        selection: Dict[str, Any],
        planner_output: Dict[str, Any],
        exec_results: Dict[str, Dict[str, Any]],
    ) -> str:
        """
        Buat prompt untuk mengevaluasi kueri yang gagal/ kosong.
        """
        selection_json = json.dumps(selection, ensure_ascii=False, indent=2)
        planner_json = json.dumps(planner_output, ensure_ascii=False, indent=2)

        # Ringkasan hasil eksekusi
        parts: List[str] = []
        for key, res in exec_results.items():
            err = res.get("error")
            row_count = res.get("row_count") or 0
            cols = res.get("cols") or []
            rows = res.get("rows") or []

            parts.append(f"### Query index: {key}")
            parts.append(f"- raw_sql       : {res.get('raw_sql')}")
            parts.append(f"- validated_sql : {res.get('validated_sql')}")
            parts.append(f"- error         : {err!r}")
            parts.append(f"- row_count     : {row_count}")

            if not err and row_count > 0:
                parts.append("- sample rows:")
                parts.append(_rows_to_markdown_sample(rows, cols, max_rows=5))
            parts.append("")

        exec_summary = "\n".join(parts)

        instructions = f"""
Anda adalah LLM yang bertugas mengevaluasi kueri SQL DuckDB untuk data warehouse APBD.

Pipeline:
  natural language → intent JSON → RAG akun → account_selector → SQL planner
  → eksekusi DuckDB → **EVALUASI KESALAHAN (ANDA)** → visualizer

Data yang Anda terima:
1) JSON selection (ringkasan intent + akun terpilih).
2) JSON planner_output (daftar kueri SQL yang direncanakan).
3) Hasil eksekusi setiap kueri:
   - apakah ada error parsing/eksekusi,
   - berapa banyak baris yang dikembalikan,
   - sampel baris (jika ada).

TUGAS:
- Identifikasi kueri yang BERMASALAH:
  - error (UnsafeQueryError / DuckDBError),
  - ATAU berhasil jalan tapi row_count == 0 sehingga tidak berguna
    untuk visualisasi yang dimaksud di selection.query_normalized.
- Jika SEMUA kueri sudah:
  - bebas error, dan
  - mengembalikan data yang masuk akal (row_count > 0),
  maka:
    - set "should_retry" = false,
    - "fixed_sql" = [],
    - "notes" jelaskan bahwa kueri sudah cukup baik.

- Jika ada kueri yang bermasalah (termasuk row_count == 0):
  - pikirkan bagaimana memperbaiki kueri tersebut dengan:
    - tetap menggunakan skema tabel yang ada,
    - tetap **read-only SELECT** (tanpa INSERT/UPDATE/DELETE/DDL),
    - tanpa fungsi PRAGMA atau eksekusi khusus.
  - Anda boleh:
    - menghapus filter yang terlalu ketat,
    - menambahkan join ringan ke dim_account/dim_region bila benar-benar perlu,
    - memecah kueri besar menjadi beberapa kueri mentah yang lebih sederhana.
  - Usulkan 1..N kueri pengganti pada field "fixed_sql".

PENYEBAB UMUM row_count == 0 DAN CARA MEMPERBAIKINYA:
1. Filter account_key terlalu spesifik / typo:
   - Cek apakah account_key yang difilter memang ada di data.
   - Gunakan LIKE '%keyword%' atau ILIKE untuk pencarian lebih fleksibel.
   - Atau hilangkan filter account_key sama sekali dan andalkan filter lain.

2. Filter wilayah tidak cocok dengan data:
   - Nama provinsi harus diawali "Provinsi " (mis. "Provinsi Jawa Tengah").
   - Nama pemda harus sesuai format: "Kab. X" atau "Kota X" atau "Provinsi X".
   - Gunakan ILIKE untuk case-insensitive matching.

3. Filter tahun di luar range data:
   - Data APBD umumnya tersedia 2019-2024.
   - Pastikan filter tahun dalam range yang valid.

4. Filter jenis salah:
   - Hanya ada dua nilai: 'Anggaran' atau 'Realisasi' (case-sensitive).

5. Kombinasi filter terlalu ketat:
   - Coba longgarkan satu atau lebih filter.
   - Prioritaskan filter yang paling penting untuk intent pengguna.

BATASAN:
- Semua kueri harus kompatibel dengan DuckDB.
- Semua kueri harus berupa satu statement SELECT tunggal.
- Jangan pakai komentar (--, /* */), PRAGMA, CALL, EXEC, dll.
- Jangan melakukan agregasi kompleks bila bisa ditunda;
  fokus untuk mengembalikan baris mentah yang dibutuhkan selection.

SKEMA TABEL (RINGKAS):

1. fact_apbd (
     tahun BIGINT,
     jenis VARCHAR,             -- 'Anggaran' atau 'Realisasi'
     provinsi VARCHAR,          -- 'Provinsi Jawa Barat', ...
     namapemda_std VARCHAR,     -- 'Kab. Bandung', 'Kota Bandung', dst.
     pulau VARCHAR,             -- 'Jawa', 'Sumatera', ...
     account_key VARCHAR,       -- kode akun level 3, mis. '511. Belanja Pegawai'
     value_idr BIGINT,
     row_count INTEGER,
     duplicate_collapsed BOOLEAN,
     account_granularity VARCHAR,
     region_level VARCHAR,
     first_year_seen INTEGER,
     region_unstable BOOLEAN,
     flags_dq VARCHAR
   )

2. dim_account (
     level1 VARCHAR,
     level2a VARCHAR,
     level3a VARCHAR,
     account_key VARCHAR,
     label_short VARCHAR,
     account_depth INTEGER
   )

3. dim_region (
     provinsi VARCHAR,
     namapemda_std VARCHAR,
     first_year_seen INTEGER,
     last_year_seen INTEGER,
     pulau VARCHAR
   )

FORMAT OUTPUT YANG WAJIB:

Kembalikan HANYA SATU objek JSON dengan skema:

{{
  "should_retry": true,
  "fixed_sql": [
    "SELECT ...",
    "SELECT ..."
  ],
  "notes": "Penjelasan singkat: kueri awal gagal karena ..., perbaikan dilakukan dengan ..."
}}

Aturan:
- Jika tidak perlu perbaikan, set:
    "should_retry": false,
    "fixed_sql": [],
    "notes": "..."
- Jangan tulis teks lain di luar JSON.
- Jangan gunakan blok ``` markdown.

==============================
SELECTION JSON
==============================

{selection_json}

==============================
PLANNER OUTPUT JSON
==============================

{planner_json}

==============================
HASIL EKSEKUSI SQL
==============================

{exec_summary}

==============================
OUTPUT JSON
==============================

Tuliskan SATU objek JSON sesuai skema:
"""
        return instructions

    def propose_fixes(
        self,
        selection: Dict[str, Any],
        planner_output: Dict[str, Any],
        exec_results: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Panggil LLM untuk mengusulkan perbaikan kueri.

        Jika parsing/LLM gagal, akan kembali default:
          { "should_retry": False, "fixed_sql": [], "notes": "...error..." }
        """
        prompt = self._build_prompt(selection, planner_output, exec_results)

        resp = self.client.models.generate_content(
            model=self.model_name,
            contents=prompt,
        )

        raw_text = getattr(resp, "text", None)
        if not raw_text:
            try:
                parts: List[str] = []
                for p in resp.candidates[0].content.parts:
                    if hasattr(p, "text") and p.text:
                        parts.append(p.text)
                raw_text = "\n".join(parts).strip()
            except Exception as e:
                return {
                    "should_retry": False,
                    "fixed_sql": [],
                    "notes": f"Tidak dapat mengekstrak teks dari respons LLM: {e}",
                }

        try:
            data = self._extract_json(raw_text)
        except Exception as e:
            return {
                "should_retry": False,
                "fixed_sql": [],
                "notes": f"Gagal parse JSON dari LLM: {e}",
            }

        # Normalisasi field
        should_retry = bool(data.get("should_retry", False))
        fixed_sql = data.get("fixed_sql") or []
        notes = data.get("notes") or ""

        # Pastikan list[str]
        cleaned_fixed: List[str] = []
        for q in fixed_sql:
            if isinstance(q, str) and q.strip():
                cleaned_fixed.append(q.strip())

        return {
            "should_retry": bool(should_retry and bool(cleaned_fixed)),
            "fixed_sql": cleaned_fixed,
            "notes": str(notes),
        }


# -------------------------------------------------------------------
# Orkestrator: eksekusi + LLM repair satu ronde
# -------------------------------------------------------------------

def execute_with_llm_repair(
    con: duckdb.DuckDBPyConnection,
    queries: Union[str, List[str]],
    selection: Dict[str, Any],
    planner_output: Dict[str, Any],
    model_name: str = "gemini-2.5-flash-lite",
) -> Dict[str, Any]:
    """
    Jalankan kueri + minta LLM memperbaiki jika ada yang gagal / kosong.

    Return dict:

    {
      "initial_results": { ... hasil execute awal ... },
      "llm_repair": {
          "should_retry": bool,
          "fixed_sql": [ ... ],
          "notes": "..."
      } atau None,
      "fixed_results": { ... hasil execute kueri perbaikan ... } atau None
    }
    """
    # 1) Eksekusi awal
    initial_results = execute(con, queries)

    # Cek apakah ada yang gagal/0-row
    has_problem = False
    for res in initial_results.values():
        if res.get("error") or (res.get("row_count", 0) == 0):
            has_problem = True
            break

    if not has_problem:
        # Semua kueri aman dan ada datanya → tidak perlu LLM repair
        return {
            "initial_results": initial_results,
            "llm_repair": None,
            "fixed_results": None,
        }

    # 2) Minta LLM usulkan kueri perbaikan
    evaluator = SQLFailureLLM(model_name=model_name)
    repair_info = evaluator.propose_fixes(selection, planner_output, initial_results)

    if not repair_info.get("should_retry") or not repair_info.get("fixed_sql"):
        # LLM memutuskan tidak perlu/ tidak bisa memperbaiki
        return {
            "initial_results": initial_results,
            "llm_repair": repair_info,
            "fixed_results": None,
        }

    # 3) Eksekusi kueri perbaikan satu ronde
    fixed_sql_list = repair_info["fixed_sql"]
    fixed_results = execute(con, fixed_sql_list)

    return {
        "initial_results": initial_results,
        "llm_repair": repair_info,
        "fixed_results": fixed_results,
    }
