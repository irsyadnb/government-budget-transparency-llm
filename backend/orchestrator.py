#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# File: ./backend/orchestrator.py
#
# Fungsi:
# - Menjadi "pipa utama" (pipeline) yang memanggil:
#     1) Intent normalizer (LLM)
#     2) RAG akun APBD (ChromaDB + Gemini embedding)
#     3) Account selector (LLM)
#     4) SQL planner (LLM)
#     5) SQL executor + LLM repair (DuckDB)
#     6) SQL evaluator (LLM)
#     7) Vega schema planner (LLM)
#     8) Vega schema executor (validation)
#
# Cara pakai (dari root project):
#   python ./backend/orchestrator.py --query "teks kueri ..."
#
# Catatan:
# - Pipeline ini dipisah dari app.py (misalnya FastAPI/Flask) agar mudah dites
#   dan bisa dipanggil dari berbagai lingkungan (CLI, API, batch, dsb).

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
from vega_schema_planner import VegaSchemaPlanner
from vega_schema_executor import VegaSchemaExecutor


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


def _open_duckdb_connection(duckdb_path: Path) -> duckdb.DuckDBPyConnection:
    """
    Membuka koneksi ke DuckDB yang sama dengan ingest_apbd_duckdb.py:
      ./backend/warehouse/duckdb/apbd.duckdb
    """
    print(f"[DEBUG] Open DuckDB at: {duckdb_path}")
    return duckdb.connect(str(duckdb_path))


# -----------------------------
# Helper selection → SQL planner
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


# -----------------------------
# Orchestrator class
# -----------------------------


class Orchestrator:
    """
    Orchestrator pipeline tingkat tinggi.

    Pipeline lengkap:
    - Step 1: IntentNormalizer → intent_json
    - Step 2: RAG akun (ChromaDB) → account_candidates
    - Step 3: AccountSelector (LLM) → selected_accounts
    - Step 4: SQLPlanner (LLM) → sql_plan
    - Step 5: SQLExecutor + LLM repair (DuckDB) → execution_results
    - Step 6: SQLEvaluator (LLM) → evaluation
    - Step 7: VegaSchemaPlanner (LLM) → vega_spec
    - Step 8: VegaSchemaExecutor → validated_vega
    """

    def __init__(
        self,
        model_name: str = "gemini-2.5-flash-lite",
        db_path: str | None = None,  # disimpan untuk kompatibilitas, retrieve_accounts pakai default internal
        duckdb_path: str | None = None,
        top_k_retrieval: int = 8,
        save_debug_files: bool = True,
    ):
        """
        Inisialisasi orchestrator dengan semua komponen.

        Parameter:
        - model_name: nama model Gemini untuk semua LLM calls
        - db_path: path ke ChromaDB (saat ini tidak dipakai, retrieve_accounts pakai default internal)
        - duckdb_path: path ke DuckDB (default: ./backend/warehouse/duckdb/apbd.duckdb)
        - top_k_retrieval: top-k awal untuk RAG akun
        - save_debug_files: jika True, simpan artefak tiap langkah ke ./backend/temp
        """
        self.intent_normalizer = IntentNormalizer(model_name=model_name)
        self.account_selector = AccountSelector(model_name=model_name)
        self.sql_planner = SQLPlanner(model_name=model_name)
        self.vega_planner = VegaSchemaPlanner(model_name=model_name)
        self.vega_executor = VegaSchemaExecutor()

        self.model_name = model_name
        self.db_path = db_path
        self.top_k_retrieval = top_k_retrieval
        self.save_debug_files = save_debug_files

        this_file = Path(__file__).resolve()
        backend_dir = this_file.parent
        if duckdb_path is None:
            duckdb_path = str(backend_dir / "warehouse" / "duckdb" / "apbd.duckdb")
        self.duckdb_path = Path(duckdb_path)

        self.temp_dir = _ensure_temp_dir()

    # -------------------------
    # Pipeline utama
    # -------------------------

    def run_pipeline(self, user_query: str, skip_visualization: bool = False) -> Dict[str, Any]:
        """
        Menjalankan pipeline lengkap dari natural language query.

        Parameter:
        - user_query: query dari pengguna dalam bahasa natural
        - skip_visualization: jika True, skip step Vega (hanya sampai SQL evaluation)

        Return:
        - dict dengan struktur ringkas:
          {
            "intent": {...},
            "retrieval": {...},
            "selection_raw": {...},
            "selection": {...},
            "sql_plan": {...},
            "sql_execution": {...},
            "sql_evaluation": {...},
            "vega_schema": {...},
            "visualization": {...},
            "pipeline_version": "v2-sql-eval-viz",
            "status": "...",
            "user_query": "...",
            "error": "...",   # opsional
            "warning": "..."  # opsional
          }
        """
        result: Dict[str, Any] = {
            "pipeline_version": "v2-sql-eval-viz",
            "user_query": user_query,
        }

        # ---------- Step 1: Intent Normalization ----------
        print("\n=== Step 1: Intent Normalization ===")
        try:
            # Gunakan signature baru (positional) seperti di sql_executor_test
            intent = self.intent_normalizer.normalize(user_query)
            result["intent"] = intent

            print(f"feasible           : {intent.get('feasible')}")
            print(f"reason_if_rejected : {intent.get('reason_if_rejected')}")
            print(f"query_normalized   : {intent.get('query_normalized')}")
            print(f"retrieval_embedding_text : {intent.get('retrieval_embedding_text')}")
            print()

            if self.save_debug_files:
                intent_path = self.temp_dir / "intent.txt"
                _save_text(intent_path, json.dumps(intent, ensure_ascii=False, indent=2))
                print(f"[FILE] Intent disimpan ke: {intent_path}")
                print()

            if not intent.get("feasible"):
                result["status"] = "rejected"
                result["error"] = "Query tidak dapat dipenuhi: " + (
                    intent.get("reason_if_rejected") or "Unknown reason"
                )

                if self.save_debug_files:
                    retrieval_path = self.temp_dir / "retrieval.txt"
                    selection_path = self.temp_dir / "account_selection.txt"
                    query_path = self.temp_dir / "sql_query.txt"
                    exec_initial_path = self.temp_dir / "sql_execution_initial.txt"
                    exec_repair_path = self.temp_dir / "sql_execution_llm_repair.txt"
                    exec_fixed_path = self.temp_dir / "sql_execution_fixed.txt"
                    eval_path = self.temp_dir / "sql_evaluation.txt"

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

                return result

        except Exception as e:
            result["error"] = f"Intent normalization failed: {str(e)}"
            result["status"] = "failed_intent"
            return result

        # ---------- Step 2: Account Retrieval (RAG) ----------
        print("=== Step 2: RAG AKUN (RETRIEVER) ===")
        try:
            retrieval_results: List[Dict[str, Any]] = retrieve_accounts(
                intent, top_k=self.top_k_retrieval
            )

            result["retrieval"] = {
                "candidate_count": len(retrieval_results),
                "candidates": retrieval_results,
            }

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

            if self.save_debug_files:
                retrieval_path = self.temp_dir / "retrieval.txt"
                _save_text(retrieval_path, json.dumps(retrieval_results, ensure_ascii=False, indent=2))
                print(f"[FILE] Hasil retrieval disimpan ke: {retrieval_path}")
                print()

        except Exception as e:
            result["error"] = f"Account retrieval failed: {str(e)}"
            result["status"] = "failed_retrieval"
            return result

        # ---------- Step 3: Account Selection ----------
        print("=== Step 3: PEMILIHAN AKUN (ACCOUNT SELECTOR) ===")
        try:
            selection_raw: Dict[str, Any] = self.account_selector.select_accounts(
                intent, retrieval_results
            )
            result["selection_raw"] = selection_raw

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

            selection_for_planner = _build_selection_for_planner(
                intent=intent,
                selection_raw=selection_raw,
            )
            result["selection"] = selection_for_planner

            if self.save_debug_files:
                selection_path = self.temp_dir / "account_selection.txt"
                _save_text(selection_path, json.dumps(selection_for_planner, ensure_ascii=False, indent=2))
                print(f"[FILE] Hasil pemilihan akun (gabung intent) disimpan ke: {selection_path}")
                print()

            if not selected_accounts:
                result["error"] = (
                    "Tidak ada akun yang terpilih: "
                    + (selection_raw.get("notes_for_sql_planner") or "")
                )
                result["status"] = "no_accounts_selected"
                return result

        except Exception as e:
            result["error"] = f"Account selection failed: {str(e)}"
            result["status"] = "failed_selection"
            return result

        # ---------- Step 4: SQL Planning ----------
        print("=== Step 4: PERANCANGAN KUERI SQL (SQL PLANNER) ===")
        try:
            sql_plan: Dict[str, Any] = self.sql_planner.create_query(selection_for_planner)
            result["sql_plan"] = sql_plan

            print("SQL Planner output (ringkas):")
            print(f"- jumlah sql_queries      : {len(sql_plan.get('sql_queries') or [])}")
            print(f"- notes_for_visualizer    : {(sql_plan.get('notes_for_visualizer') or '')[:120]}...")
            print(
                f"- notes_for_evaluator     : "
                f"{(sql_plan.get('notes_for_evaluator') or '')[:120] if 'notes_for_evaluator' in sql_plan else ''}..."
            )
            print()

            if self.save_debug_files:
                query_path = self.temp_dir / "sql_query.txt"
                _save_text(query_path, json.dumps(sql_plan, ensure_ascii=False, indent=2))
                print(f"[FILE] Hasil SQL planner disimpan ke: {query_path}")
                print()

        except Exception as e:
            result["error"] = f"SQL planning failed: {str(e)}"
            result["status"] = "failed_sql_planning"
            return result

        # ---------- Step 5: SQL Execution + LLM repair ----------
        print("=== Step 5: EKSEKUSI KUERI SQL + LLM REPAIR ===")
        sql_queries = sql_plan.get("sql_queries") or []

        if not sql_queries:
            print("Tidak ada sql_queries dari planner; lewati eksekusi DuckDB dan evaluator.")
            if self.save_debug_files:
                exec_initial_path = self.temp_dir / "sql_execution_initial.txt"
                exec_repair_path = self.temp_dir / "sql_execution_llm_repair.txt"
                exec_fixed_path = self.temp_dir / "sql_execution_fixed.txt"
                eval_path = self.temp_dir / "sql_evaluation.txt"

                _save_text(exec_initial_path, "// sql_queries kosong; tidak ada eksekusi.\n")
                _save_text(exec_repair_path, "// sql_queries kosong; tidak ada LLM repair.\n")
                _save_text(exec_fixed_path, "// sql_queries kosong; tidak ada eksekusi perbaikan.\n")
                _save_text(eval_path, "// sql_queries kosong; evaluator tidak dijalankan.\n")

                print(f"[FILE] SQL execution kosong disimpan ke : {exec_initial_path}")
                print(f"[FILE] LLM repair kosong disimpan ke    : {exec_repair_path}")
                print(f"[FILE] SQL execution fixed kosong ke    : {exec_fixed_path}")
                print(f"[FILE] SQL evaluation kosong ke         : {eval_path}")
                print()

            result["status"] = "failed_sql_planning_no_query"
            result["warning"] = "SQL planner tidak menghasilkan sql_queries; eksekusi & viz dilewati."
            return result

        try:
            con = _open_duckdb_connection(self.duckdb_path)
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

            if self.save_debug_files:
                exec_initial_path = self.temp_dir / "sql_execution_initial.txt"
                exec_repair_path = self.temp_dir / "sql_execution_llm_repair.txt"
                exec_fixed_path = self.temp_dir / "sql_execution_fixed.txt"

                _save_text(exec_initial_path, json.dumps(initial_results, ensure_ascii=False, indent=2))
                _save_text(
                    exec_repair_path,
                    json.dumps(llm_repair, ensure_ascii=False, indent=2)
                    if llm_repair is not None
                    else "null\n",
                )
                _save_text(
                    exec_fixed_path,
                    json.dumps(fixed_results, ensure_ascii=False, indent=2)
                    if fixed_results is not None
                    else "null\n",
                )

                print(f"[FILE] Hasil eksekusi awal disimpan ke : {exec_initial_path}")
                print(f"[FILE] Info LLM repair disimpan ke    : {exec_repair_path}")
                print(f"[FILE] Hasil eksekusi perbaikan ke    : {exec_fixed_path}")
                print()

            result["sql_execution"] = {
                "initial_results": initial_results,
                "llm_repair": llm_repair,
                "fixed_results": fixed_results,
            }

        except Exception as e:
            result["error"] = f"SQL execution failed: {str(e)}"
            result["status"] = "failed_sql_execution"
            return result

        # ---------- Step 6: SQL Evaluator (LLM) ----------
        print("=== LANGKAH 6: SQL EVALUATOR (LLM) ===")

        results_for_eval = fixed_results if fixed_results else initial_results
        if not results_for_eval:
            print("Tidak ada hasil eksekusi (awal maupun perbaikan) untuk dievaluasi.")

            if self.save_debug_files:
                eval_path = self.temp_dir / "sql_evaluation.txt"
                _save_text(eval_path, "// tidak ada hasil eksekusi; evaluator dilewati.\n")
                print(f"[FILE] Hasil evaluator kosong disimpan ke: {eval_path}")
                print()

            result["status"] = "no_sql_results_for_evaluation"
            result["warning"] = "Tidak ada hasil eksekusi SQL untuk dievaluasi."
            return result

        try:
            evaluator = SQLEvaluator()
            evaluation = evaluator.evaluate_query(
                selection=selection_for_planner,
                planner_output=sql_plan,
                results=results_for_eval,
            )
            result["sql_evaluation"] = evaluation

            print("Ringkasan evaluator:")
            ok_flags = evaluation.get("sql_queries_ok") or []
            comments_ok = evaluation.get("comments_ok") or []
            for idx, ok in enumerate(ok_flags):
                comment = comments_ok[idx] if idx < len(comments_ok) else ""
                print(f"- Query #{idx}: ok={ok}, komentar={comment[:160]}...")
            print()

            if self.save_debug_files:
                eval_path = self.temp_dir / "sql_evaluation.txt"
                _save_text(eval_path, json.dumps(evaluation, ensure_ascii=False, indent=2))
                print(f"[FILE] Hasil evaluator SQL disimpan ke : {eval_path}")
                print()

        except Exception as e:
            result["error"] = f"SQL evaluation failed: {str(e)}"
            result["status"] = "failed_sql_evaluation"
            return result

        # Skip visualization jika diminta
        if skip_visualization:
            result["status"] = "success_no_viz"
            return result

        # ---------- Step 7: Vega Schema Planning ----------
        print("=== LANGKAH 7: VEGA SCHEMA PLANNING ===")
        execution_results_for_viz = results_for_eval

        # Cek apakah ada data untuk divisualisasikan
        has_data = any(
            (not r.get("error")) and (r.get("row_count") or 0) > 0
            for r in execution_results_for_viz.values()
        )
        if not has_data:
            result["warning"] = "Query berhasil dijalankan tetapi tidak mengembalikan data."
            result["status"] = "no_data"
            return result

        try:
            vega_schema = self.vega_planner.create_vega_schema(
                intent=intent,
                sql_plan=sql_plan,
                execution_results=execution_results_for_viz,
            )
            result["vega_schema"] = vega_schema
            print("Vega schema generated successfully")

            if self.save_debug_files:
                vega_schema_path = self.temp_dir / "vega_schema.txt"
                _save_text(vega_schema_path, json.dumps(vega_schema, ensure_ascii=False, indent=2))
                print(f"[FILE] Vega schema (raw) disimpan ke : {vega_schema_path}")
                print()

        except Exception as e:
            result["error"] = f"Vega schema planning failed: {str(e)}"
            result["status"] = "failed_vega_planning"
            return result

        # ---------- Step 8: Vega Schema Validation ----------
        print("=== LANGKAH 8: VEGA SCHEMA VALIDATION ===")
        try:
            validated_vega = self.vega_executor.execute(vega_schema)
            result["visualization"] = validated_vega
            print("Vega schema validated successfully")

            if self.save_debug_files:
                vega_validated_path = self.temp_dir / "vega_schema_validated.txt"
                _save_text(
                    vega_validated_path,
                    json.dumps(validated_vega, ensure_ascii=False, indent=2),
                )
                print(f"[FILE] Vega schema (validated) disimpan ke : {vega_validated_path}")
                print()

        except Exception as e:
            result["error"] = f"Vega schema validation failed: {str(e)}"
            result["status"] = "failed_vega_validation"
            return result

        result["status"] = "success"
        return result


# -----------------------------
# CLI entrypoint
# -----------------------------


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Orchestrator pipeline APBD lengkap: "
            "Intent → RAG → Selection → SQL Planner → SQL Exec+Repair → SQL Evaluator → Vega."
        )
    )
    parser.add_argument(
        "--query",
        "-q",
        required=True,
        help="Kueri bahasa alami dari pengguna.",
    )
    parser.add_argument(
        "--model",
        default="gemini-2.5-flash-lite",
        help="Nama model Gemini yang digunakan untuk semua LLM calls.",
    )
    parser.add_argument(
        "--skip-viz",
        action="store_true",
        help="Skip visualization step (hanya sampai SQL evaluation).",
    )
    parser.add_argument(
        "--duckdb-path",
        help="Path ke DuckDB (default: ./backend/warehouse/duckdb/apbd.duckdb).",
    )
    parser.add_argument(
        "--k",
        type=int,
        default=8,
        help="Top-k awal dari RAG akun (default: 8).",
    )
    parser.add_argument(
        "--output",
        "-o",
        help="Path untuk menyimpan hasil ke file JSON (opsional).",
    )
    args = parser.parse_args()

    orch = Orchestrator(
        model_name=args.model,
        duckdb_path=args.duckdb_path,
        top_k_retrieval=args.k,
        save_debug_files=True,
    )

    print(f"\n{'='*70}")
    print("ORCHESTRATOR PIPELINE APBD")
    print(f"{'='*70}")
    print(f"Query: {args.query}")
    print(f"Model: {args.model}")
    print(f"{'='*70}\n")

    result = orch.run_pipeline(
        user_query=args.query,
        skip_visualization=args.skip_viz,
    )

    print(f"\n{'='*70}")
    print("PIPELINE RESULT")
    print(f"{'='*70}")
    print(f"Status: {result.get('status', 'unknown')}")

    if "error" in result:
        print(f"Error: {result['error']}")

    if "warning" in result:
        print(f"Warning: {result['warning']}")

    if result.get("status") in {"success", "success_no_viz"}:
        print("\n✓ Pipeline completed successfully!")

        if "intent" in result:
            print(f"\n  Intent: {result['intent'].get('query_normalized', '')}")

        if "selection" in result:
            selected = result["selection"].get("selected_accounts", [])
            print(f"  Selected accounts: {len(selected)}")
            for acc in selected[:3]:
                print(f"    - {acc.get('jalur', acc.get('base_id'))}")

        if "sql_plan" in result:
            queries = result["sql_plan"].get("sql_queries", [])
            print(f"  SQL queries: {len(queries)}")

        if "sql_execution" in result:
            exec_res = result["sql_execution"].get("initial_results", {})
            success_count = sum(1 for r in exec_res.values() if not r.get("error"))
            print(f"  Query results: {success_count}/{len(exec_res)} queries successful")

        if not args.skip_viz and "visualization" in result:
            print("  Visualization: ✓ Schema validated")
            narrative = result["visualization"].get("narrative", "")
            if narrative:
                print(f"  Narrative: {narrative[:100]}...")

    print(f"{'='*70}\n")

    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2, default=str)
        print(f"Results saved to: {output_path}\n")

    print("\n=== FULL JSON RESULT ===\n")
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
