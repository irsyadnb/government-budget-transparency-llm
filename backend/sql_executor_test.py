# ./backend/sql_executor_test.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# File: ./backend/sql_executor_test.py
#
# Fungsi:
# - Sanity test end-to-end tahap awal pipeline:
#     1) Intent normalizer   (intent_normalizer.IntentNormalizer)
#     2) Account retriever   (rag.account_retriever.retrieve_accounts)
#     3) Account selector    (rag.account_selector.AccountSelector)
#     4) SQL planner         (warehouse.sql_planner.SQLPlanner)
#     5) SQL executor+LLM    (warehouse.sql_executor.execute_with_llm_repair)
#     6) SQL evaluator (LLM) (warehouse.sql_evaluator.SQLEvaluator)
#
# - Menyimpan hasil tiap langkah ke ./backend/temp:
#     - intent.txt
#     - retrieval.txt
#     - account_selection.txt          (SEKARANG: intent + selected_accounts)
#     - sql_query.txt
#     - sql_execution_initial.txt
#     - sql_execution_llm_repair.txt
#     - sql_execution_fixed.txt
#     - sql_evaluation.txt
#
# Cara pakai (dari direktori ./backend):
#   python sql_executor_test.py \
#       --query "Bandingkan belanja pegawai antara pulau Jawa dan Sumatera 2019-2024, tampilkan share per tahun."
#
# Prasyarat:
#   - Semua modul pipeline sudah ada (intent_normalizer, rag, sql_planner, sql_executor, sql_evaluator).
#   - ChromaDB akun sudah terisi di ./backend/rag/chroma_db.
#   - DuckDB sudah di-setup lewat ./backend/warehouse/ingest_apbd_duckdb.py
#   - .env berisi GOOGLE_API_KEY atau GEMINI_API_KEY yang valid.
#

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

import duckdb

from intent_normalizer import IntentNormalizer
from rag.account_retriever import retrieve_accounts
from rag.account_selector import AccountSelector
from warehouse.sql_planner import SQLPlanner
from warehouse.sql_executor import execute_with_llm_repair
from warehouse.sql_evaluator import SQLEvaluator


# -----------------------------
# Utilitas penyimpanan ke file
# -----------------------------


def _ensure_temp_dir() -> Path:
    """
    Membuat direktori ./backend/temp jika belum ada.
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


# -----------------------------
# Helper DuckDB
# -----------------------------


def _open_duckdb_connection() -> duckdb.DuckDBPyConnection:
    """
    Membuka koneksi ke DuckDB yang sama dengan ingest_apbd_duckdb.py:
      ./backend/warehouse/duckdb/apbd.duckdb
    """
    this_file = Path(__file__).resolve()
    backend_dir = this_file.parent  # ./backend
    duckdb_path = backend_dir / "warehouse" / "duckdb" / "apbd.duckdb"

    print(f"[DEBUG] Open DuckDB at: {duckdb_path}")
    return duckdb.connect(str(duckdb_path))


# -----------------------------
# Pipeline end-to-end
# -----------------------------


def _build_selection_for_planner(
    intent: Dict[str, Any],
    selection_raw: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Menggabungkan intent JSON (time/regions/constraints/operations/visualization_hint)
    dengan hasil AccountSelector (selected_accounts, notes_for_sql_planner, dst)
    menjadi satu objek 'selection' yang dipakai SQLPlanner + SQLExecutor + SQLEvaluator.
    """
    time = intent.get("time") or {}
    regions = intent.get("regions") or {}
    constraints = intent.get("constraints") or {}
    top_n = intent.get("top_n") or {}
    visualization_hint = intent.get("visualization_hint") or {}

    selection_for_planner: Dict[str, Any] = {
        # --- dari intent normalizer ---
        "query_normalized": intent.get("query_normalized"),
        "time": {
            "from_year": time.get("from_year"),
            "to_year": time.get("to_year"),
            "raw": time.get("raw") or "",
        },
        "regions": {
            "level": regions.get("level") or "unknown",
            "include_pulau": regions.get("include_pulau") or [],
            "include_provinsi": regions.get("include_provinsi") or [],
            "include_namapemda": regions.get("include_namapemda") or [],
            "exclude_pulau": regions.get("exclude_pulau") or [],
            "exclude_provinsi": regions.get("exclude_provinsi") or [],
            "exclude_namapemda": regions.get("exclude_namapemda") or [],
        },
        "constraints": {
            "jenis": constraints.get("jenis"),
            "region_level": constraints.get("region_level"),
        },
        "operations": intent.get("operations") or [],
        "top_n": {
            "n": top_n.get("n"),
            "dimension": top_n.get("dimension"),
        },
        "visualization_hint": {
            "preferred": visualization_hint.get("preferred") or [],
            "comment": visualization_hint.get("comment") or "",
        },

        # --- dari AccountSelector ---
        "selection_strategy": selection_raw.get("selection_strategy"),
        "selected_accounts": selection_raw.get("selected_accounts") or [],
        "notes_for_sql_planner": selection_raw.get("notes_for_sql_planner") or "",
    }

    return selection_for_planner


def run_full_test(query: str, top_k_retrieval: int = 8) -> None:
    """
    Menjalankan:
      1) IntentNormalizer.normalize
      2) retrieve_accounts
      3) AccountSelector.select_accounts
      4) SQLPlanner.create_query
      5) SQL Executor (execute_with_llm_repair)
      6) SQLEvaluator.evaluate_query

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

    intent_path = temp_dir / "intent.txt"
    _save_text(intent_path, json.dumps(intent, ensure_ascii=False, indent=2))
    print(f"[FILE] Intent disimpan ke: {intent_path}")
    print()

    if not intent.get("feasible"):
        print("Intent tidak feasible menurut normalizer, proses berhenti di sini.")
        retrieval_path = temp_dir / "retrieval.txt"
        selection_path = temp_dir / "account_selection.txt"
        query_path = temp_dir / "sql_query.txt"
        exec_initial_path = temp_dir / "sql_execution_initial.txt"
        exec_repair_path = temp_dir / "sql_execution_llm_repair.txt"
        exec_fixed_path = temp_dir / "sql_execution_fixed.txt"
        eval_path = temp_dir / "sql_evaluation.txt"

        _save_text(retrieval_path, "// intent.feasible == false; tidak ada retrieval.\n")
        _save_text(selection_path, "// intent.feasible == false; tidak ada pemilihan akun.\n")
        _save_text(query_path, "// intent.feasible == false; tidak ada SQL planner.\n")
        _save_text(exec_initial_path, "// intent.feasible == false; tidak ada eksekusi.\n")
        _save_text(exec_repair_path, "// intent.feasible == false; tidak ada LLM repair.\n")
        _save_text(exec_fixed_path, "// intent.feasible == false; tidak ada eksekusi perbaikan.\n")
        _save_text(eval_path, "// intent.feasible == false; evaluator tidak dijalankan.\n")

        print(f"[FILE] Retrieval kosong disimpan ke      : {retrieval_path}")
        print(f"[FILE] Account selection kosong disimpan : {selection_path}")
        print(f"[FILE] SQL planner kosong disimpan       : {query_path}")
        print(f"[FILE] SQL execution awal kosong ke      : {exec_initial_path}")
        print(f"[FILE] SQL execution repair kosong ke    : {exec_repair_path}")
        print(f"[FILE] SQL execution fixed kosong ke     : {exec_fixed_path}")
        print(f"[FILE] SQL evaluation kosong ke          : {eval_path}")
        print()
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
                f"[{r.get('kategori')}] kode={r.get('kode_unik')} "
                f"lvl={r.get('level')} versi={r.get('versi')}"
            )
            print(f"    jalur   : {r.get('jalur')}")
        print()

    retrieval_path = temp_dir / "retrieval.txt"
    _save_text(retrieval_path, json.dumps(retrieval_results, ensure_ascii=False, indent=2))
    print(f"[FILE] Hasil retrieval disimpan ke: {retrieval_path}")
    print()

    # 3) Account selection (LLM pemilih akun)
    print("=== LANGKAH 3: PEMILIHAN AKUN (ACCOUNT SELECTOR) ===")
    selector = AccountSelector()
    selection_raw: Dict[str, Any] = selector.select_accounts(intent, retrieval_results)

    selected_accounts = selection_raw.get("selected_accounts") or []
    print(f"selection_strategy : {selection_raw.get('selection_strategy')}")
    print(f"jumlah selected    : {len(selected_accounts)}")
    notes_sql = selection_raw.get("notes_for_sql_planner") or ""
    print(f"notes_for_sql_planner (ringkas): {notes_sql[:160]}...")
    print()

    for idx, a in enumerate(selected_accounts, start=1):
        print(
            f"{idx:>2}. base_id={a['base_id']} "
            f"[{a.get('kategori')}] kode={a.get('kode_unik')} "
            f"lvl={a.get('level')} rol={a.get('role')}"
        )
        reason = a.get("reason") or ""
        snippet = (reason[:200] + "…") if len(reason) > 200 else reason
        print(f"    reason : {snippet}")
        print()

    # 3b) gabungkan intent + selection_raw → selection_for_planner
    selection_for_planner = _build_selection_for_planner(intent=intent, selection_raw=selection_raw)

    selection_path = temp_dir / "account_selection.txt"
    _save_text(selection_path, json.dumps(selection_for_planner, ensure_ascii=False, indent=2))
    print(f"[FILE] Hasil pemilihan akun (gabung intent) disimpan ke: {selection_path}")
    print()

    # 4) SQL Planner
    print("=== LANGKAH 4: PERANCANGAN KUERI SQL (SQL PLANNER) ===")
    planner = SQLPlanner()
    sql_plan: Dict[str, Any] = planner.create_query(selection_for_planner)

    print("SQL Planner output (ringkas):")
    print(f"- jumlah sql_queries      : {len(sql_plan.get('sql_queries') or [])}")
    print(f"- notes_for_visualizer    : {(sql_plan.get('notes_for_visualizer') or '')[:120]}...")
    print(f"- notes_for_evaluator     : {(sql_plan.get('notes_for_evaluator') or '')[:120] if 'notes_for_evaluator' in sql_plan else ''}...")
    print()

    query_path = temp_dir / "sql_query.txt"
    _save_text(query_path, json.dumps(sql_plan, ensure_ascii=False, indent=2))
    print(f"[FILE] Hasil SQL planner disimpan ke: {query_path}")
    print()

    # 5) SQL Executor + LLM repair
    print("=== LANGKAH 5: EKSEKUSI KUERI SQL + LLM REPAIR ===")

    sql_queries = sql_plan.get("sql_queries") or []
    if not sql_queries:
        print("Tidak ada sql_queries dari planner; lewati eksekusi DuckDB dan evaluator.")
        exec_initial_path = temp_dir / "sql_execution_initial.txt"
        exec_repair_path = temp_dir / "sql_execution_llm_repair.txt"
        exec_fixed_path = temp_dir / "sql_execution_fixed.txt"
        eval_path = temp_dir / "sql_evaluation.txt"

        _save_text(exec_initial_path, "// sql_queries kosong; tidak ada eksekusi.\n")
        _save_text(exec_repair_path, "// sql_queries kosong; tidak ada LLM repair.\n")
        _save_text(exec_fixed_path, "// sql_queries kosong; tidak ada eksekusi perbaikan.\n")
        _save_text(eval_path, "// sql_queries kosong; evaluator tidak dijalankan.\n")

        print(f"[FILE] SQL execution kosong disimpan ke : {exec_initial_path}")
        print(f"[FILE] LLM repair kosong disimpan ke    : {exec_repair_path}")
        print(f"[FILE] SQL execution fixed kosong ke    : {exec_fixed_path}")
        print(f"[FILE] SQL evaluation kosong ke         : {eval_path}")
        print()
        return

    con = _open_duckdb_connection()
    try:
        exec_bundle = execute_with_llm_repair(
            con=con,
            queries=sql_queries,
            selection=selection_for_planner,
            planner_output=sql_plan,
        )
    finally:
        con.close()

    initial_results = exec_bundle.get("initial_results") or {}
    llm_repair = exec_bundle.get("llm_repair")
    fixed_results = exec_bundle.get("fixed_results") or {}

    print("Ringkasan eksekusi awal:")
    for key, res in initial_results.items():
        print(
            f"- Query #{key}: error={res.get('error')!r}, "
            f"row_count={res.get('row_count')}, "
            f"cols={len(res.get('cols') or [])}"
        )
    print()

    if llm_repair is None:
        print("LLM repair tidak dijalankan (semua kueri tampak OK atau tidak perlu perbaikan).")
    else:
        print("LLM repair info:")
        print(f"- should_retry : {llm_repair.get('should_retry')}")
        print(f"- fixed_sql    : {len(llm_repair.get('fixed_sql') or [])} kueri")
        print(f"- notes        : {(llm_repair.get('notes') or '')[:200]}...")
        print()

    if fixed_results:
        print("Ringkasan eksekusi kueri perbaikan:")
        for key, res in fixed_results.items():
            print(
                f"- Fixed Query #{key}: error={res.get('error')!r}, "
                f"row_count={res.get('row_count')}, "
                f"cols={len(res.get('cols') or [])}"
            )
        print()
    else:
        print("Tidak ada kueri perbaikan yang dieksekusi (atau semua perbaikan gagal dijalankan).")
        print()

    exec_initial_path = temp_dir / "sql_execution_initial.txt"
    exec_repair_path = temp_dir / "sql_execution_llm_repair.txt"
    exec_fixed_path = temp_dir / "sql_execution_fixed.txt"

    _save_text(exec_initial_path, json.dumps(initial_results, ensure_ascii=False, indent=2))
    _save_text(
        exec_repair_path,
        json.dumps(llm_repair, ensure_ascii=False, indent=2) if llm_repair is not None else "null\n",
    )
    _save_text(
        exec_fixed_path,
        json.dumps(fixed_results, ensure_ascii=False, indent=2) if fixed_results is not None else "null\n",
    )

    print(f"[FILE] Hasil eksekusi awal disimpan ke : {exec_initial_path}")
    print(f"[FILE] Info LLM repair disimpan ke    : {exec_repair_path}")
    print(f"[FILE] Hasil eksekusi perbaikan ke    : {exec_fixed_path}")
    print()

    # 6) SQL Evaluator (LLM)
    print("=== LANGKAH 6: SQL EVALUATOR (LLM) ===")

    results_for_eval = fixed_results if fixed_results else initial_results
    if not results_for_eval:
        print("Tidak ada hasil eksekusi (awal maupun perbaikan) untuk dievaluasi.")
        eval_path = temp_dir / "sql_evaluation.txt"
        _save_text(eval_path, "// tidak ada hasil eksekusi; evaluator dilewati.\n")
        print(f"[FILE] Hasil evaluator kosong disimpan ke: {eval_path}")
        print()
        return

    evaluator = SQLEvaluator()
    evaluation = evaluator.evaluate_query(
        selection=selection_for_planner,
        planner_output=sql_plan,
        results=results_for_eval,
    )

    print("Ringkasan evaluator:")
    ok_flags = evaluation.get("sql_queries_ok") or []
    comments_ok = evaluation.get("comments_ok") or []
    for idx, ok in enumerate(ok_flags):
        comment = comments_ok[idx] if idx < len(comments_ok) else ""
        print(f"- Query #{idx}: ok={ok}, komentar={comment[:160]}...")
    print()

    eval_path = temp_dir / "sql_evaluation.txt"
    _save_text(eval_path, json.dumps(evaluation, ensure_ascii=False, indent=2))
    print(f"[FILE] Hasil evaluator SQL disimpan ke : {eval_path}")
    print()


def main():
    ap = argparse.ArgumentParser(
        description=(
            "End-to-end sanity test: IntentNormalizer + AccountRetriever + AccountSelector "
            "+ SQLPlanner + SQLExecutor+LLM + SQLEvaluator.\n"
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
