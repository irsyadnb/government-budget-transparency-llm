#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# File: ./backend/account_selector_test.py
#
# Fungsi:
# - Sanity test end-to-end tiga langkah pertama pipeline:
#     1) Intent normalizer  (intent_normalizer.IntentNormalizer)
#     2) Account retriever  (rag.account_retriever.retrieve_accounts)
#     3) Account selector   (rag.account_selector.AccountSelector)
#
# - Selain mencetak ringkasan ke stdout, juga menyimpan hasil tiap langkah
#   sebagai file teks terpisah di ./backend/temp:
#     - ./backend/temp/intent.txt
#     - ./backend/temp/retrieval.txt
#     - ./backend/temp/account_selection.txt
#
# Cara pakai (dari direktori ./backend):
#   python account_selector_test.py \
#       --query "Bandingkan belanja pegawai antara pulau Jawa dan Sumatera 2019-2024, tampilkan share per tahun."
#
# Prasyarat:
#   - ./backend/intent_normalizer.py sudah ada dan bisa dijalankan.
#   - ./backend/rag/__init__.py sudah ada (agar 'rag' jadi package).
#   - ./backend/rag/account_retriever.py dan ./backend/rag/account_selector.py sudah ada.
#   - ChromaDB akun sudah terisi di ./backend/rag/chroma_db.
#   - .env berisi GOOGLE_API_KEY atau GEMINI_API_KEY yang valid.
#

import argparse
import json
import os
from pathlib import Path
from typing import Any, Dict, List

from intent_normalizer import IntentNormalizer
from rag.account_retriever import retrieve_accounts
from rag.account_selector import AccountSelector
from warehouse.sql_planner import SQLPlanner
from warehouse.sql_executor import execute
from warehouse.test_apbd_duckdb import resolve_db_path
from warehouse.sql_evaluator import SQLEvaluator

import duckdb

# -----------------------------
# Utilitas penyimpanan ke file
# -----------------------------

def _ensure_temp_dir() -> Path:
    """
    Membuat direktori ./backend/temp jika belum ada.

    Return:
      Path ke direktori temp.
    """
    this_file = Path(__file__).resolve()
    backend_dir = this_file.parent
    temp_dir = backend_dir / "temp"
    temp_dir.mkdir(parents=True, exist_ok=True)
    return temp_dir


def _save_text(path: Path, content: str) -> None:
    """
    Simpan konten string ke file (UTF-8).
    """
    path.write_text(content, encoding="utf-8")


def run_full_test(query: str, top_k_retrieval: int = 8) -> None:
    """
    Menjalankan:
      1) IntentNormalizer.normalize
      2) retrieve_accounts
      3) AccountSelector.select_accounts

    Dan menyimpan hasil tiap langkah ke ./backend/temp/*.txt.
    """
    temp_dir = _ensure_temp_dir()

    print("=== QUERY PENGGUNA ===")
    print(query)
    print()

    # 1) Intent normalizer
    normalizer = IntentNormalizer()
    intent: Dict[str, Any] = normalizer.normalize(query)

    print("=== LANGKAH 1: INTENT ===")
    print(f"feasible           : {intent.get('feasible')}")
    print(f"reason_if_rejected : {intent.get('reason_if_rejected')}")
    print(f"query_normalized   : {intent.get('query_normalized')}")
    print(f"retrieval_embedding_text : {intent.get('retrieval_embedding_text')}")
    print()

    # Simpan intent ke file (pretty JSON)
    intent_path = temp_dir / "intent.txt"
    _save_text(intent_path, json.dumps(intent, ensure_ascii=False, indent=2))
    print(f"[FILE] Intent disimpan ke: {intent_path}")
    print()

    if not intent.get("feasible"):
        print("Intent tidak feasible menurut normalizer, proses berhenti di sini.")
        # Tetap buat file retrieval & selection kosong agar jejak lengkap
        retrieval_path = temp_dir / "retrieval.txt"
        selection_path = temp_dir / "account_selection.txt"
        _save_text(retrieval_path, "// intent.feasible == false; tidak ada retrieval.\n")
        _save_text(
            selection_path,
            "// intent.feasible == false; tidak ada pemilihan akun.\n",
        )
        print(f"[FILE] Retrieval kosong disimpan ke: {retrieval_path}")
        print(f"[FILE] Account selection kosong disimpan ke: {selection_path}")
        return

    # 2) Account retrieval (RAG)
    print("=== LANGKAH 2: RAG AKUN (RETRIEVER) ===")
    retrieval_results: List[Dict[str, Any]] = retrieve_accounts(intent, top_k=top_k_retrieval)

    if not retrieval_results:
        print("Tidak ada akun yang ditemukan oleh retriever.")
    else:
        for idx, r in enumerate(retrieval_results[: min(5, len(retrieval_results))], start=1):
            print(
                f"{idx:>2}. base_id={r['base_id']} "
                f"dist={r['distance']:.4f} "
                f"[{r.get('kategori')}] kode={r.get('kode_unik')} lvl={r.get('level')} versi={r.get('versi')}"
            )
            print(f"    jalur   : {r.get('jalur')}")
        print()

    # Simpan retrieval ke file
    retrieval_path = temp_dir / "retrieval.txt"
    _save_text(retrieval_path, json.dumps(retrieval_results, ensure_ascii=False, indent=2))
    print(f"[FILE] Hasil retrieval disimpan ke: {retrieval_path}")
    print()

    # 3) Account selection (LLM pemilih akun)
    print("=== LANGKAH 3: PEMILIHAN AKUN (ACCOUNT SELECTOR) ===")
    selector = AccountSelector()
    selection: Dict[str, Any] = selector.select_accounts(intent, retrieval_results)

    selected_accounts = selection.get("selected_accounts") or []
    print(f"selection_strategy : {selection.get('selection_strategy')}")
    print(f"jumlah selected    : {len(selected_accounts)}")
    print(f"notes_for_sql_planner (ringkas): {selection.get('notes_for_sql_planner')[:160]}...")
    print()

    for idx, a in enumerate(selected_accounts, start=1):
        print(
            f"{idx:>2}. base_id={a['base_id']} "
            f"[{a.get('kategori')}] kode={a.get('kode_unik')} lvl={a.get('level')} rol={a.get('role')}"
        )
        reason = a.get("reason") or ""
        snippet = (reason[:200] + "…") if len(reason) > 200 else reason
        print(f"    reason : {snippet}")
        print()

    # Simpan selection ke file
    selection_path = temp_dir / "account_selection.txt"
    _save_text(selection_path, json.dumps(selection, ensure_ascii=False, indent=2))
    print(f"[FILE] Hasil pemilihan akun disimpan ke: {selection_path}")
    print()

     # 4) SQL Planner (LLM perancang SQL)
    print("=== LANGKAH 4: PERANCANGAN KUERI SQL (SQL PLANNER) ===")
    planner = SQLPlanner()
    query = planner.create_query(selection)

    print(f"results : {query}")
    print()

    # Simpan query ke file
    query_path = temp_dir / "sql_query.txt"
    _save_text(query_path, json.dumps(query, ensure_ascii=False, indent=2))
    print(f"[FILE] Hasil pemilihan akun disimpan ke: {query_path}")
    print()

    # 5) SQL Executor
    print("=== LANGKAH 5: EKSEKUSI KUERI SQL ===")
    project_root, duckdb_path = resolve_db_path()
    con = duckdb.connect(str(duckdb_path))
    execution_results = execute(con,query.get('sql_queries'))
    print(execution_results)

    # 6) SQL Evaluator
    print("=== LANGKAH 6: EVALUASI KUERI SQL ===")
    evaluator = SQLEvaluator()
    evaluation = evaluator.evaluate_query(selection,query,execution_results)
    print(evaluation)
    evaluation_path = temp_dir / "query_evaluation.txt"
    _save_text(query_path, json.dumps(query, ensure_ascii=False, indent=2))

def main():
    ap = argparse.ArgumentParser(
        description=(
            "End-to-end sanity test: IntentNormalizer + AccountRetriever + AccountSelector.\n"
            "Hasil tiap langkah disimpan ke ./backend/temp/*.txt."
        )
    )
    ap.add_argument(
        "--query",
        required=True,
        help=(
            "Kueri bahasa alami pengguna, misalnya: "
            "'Bandingkan belanja pegawai antara pulau Jawa dan Sumatera 2019-2024, tampilkan share per tahun.'"
        ),
    )
    ap.add_argument(
        "--k",
        type=int,
        default=8,
        help="Top-k awal dari RAG akun (default: 8).",
    )
    args = ap.parse_args()

    run_full_test(query=args.query, top_k_retrieval=args.k)


if __name__ == "__main__":
    main()
