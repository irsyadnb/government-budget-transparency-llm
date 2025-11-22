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
#     5) SQL executor (DuckDB)
#     6) Vega schema planner (LLM)
#     7) Vega schema executor (validation)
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
from typing import Any, Dict

import duckdb

from intent_normalizer import IntentNormalizer
from rag.account_retriever import retrieve_accounts
from rag.account_selector import AccountSelector
from warehouse.sql_planner import SQLPlanner
from warehouse.sql_executor import execute
from vega_schema_planner import VegaSchemaPlanner
from vega_schema_executor import VegaSchemaExecutor


class Orchestrator:
    """
    Orchestrator pipeline tingkat tinggi.

    Pipeline lengkap (7 steps):
    - Step 1: IntentNormalizer → intent_json
    - Step 2: RAG akun (ChromaDB) → account_candidates
    - Step 3: AccountSelector (LLM) → selected_accounts
    - Step 4: SQLPlanner (LLM) → sql_plan
    - Step 5: SQLExecutor (DuckDB) → execution_results
    - Step 6: VegaSchemaPlanner (LLM) → vega_spec
    - Step 7: VegaSchemaExecutor → validated_vega
    """

    def __init__(
        self,
        model_name: str = "gemini-2.5-flash-lite",
        db_path: str = None,
        duckdb_path: str = None,
    ):
        """
        Inisialisasi orchestrator dengan semua komponen.

        Parameter:
        - model_name: nama model Gemini untuk semua LLM calls
        - db_path: path ke ChromaDB (default: ./backend/rag/chroma_db)
        - duckdb_path: path ke DuckDB (default: ./backend/warehouse/duckdb/apbd.duckdb)
        """
        self.intent_normalizer = IntentNormalizer(model_name=model_name)
        self.account_selector = AccountSelector(model_name=model_name)
        self.sql_planner = SQLPlanner(model_name=model_name)
        self.vega_planner = VegaSchemaPlanner(model_name=model_name)
        self.vega_executor = VegaSchemaExecutor()
        
        # Setup paths
        if db_path is None:
            this_file = Path(__file__).resolve()
            db_path = str(this_file.parent / "rag" / "chroma_db")
        self.db_path = db_path
        
        if duckdb_path is None:
            this_file = Path(__file__).resolve()
            duckdb_path = str(this_file.parent / "warehouse" / "duckdb" / "apbd.duckdb")
        self.duckdb_path = duckdb_path

    def run_pipeline(self, user_query: str, skip_visualization: bool = False) -> Dict[str, Any]:
        """
        Menjalankan pipeline lengkap dari natural language query.

        Parameter:
        - user_query: query dari pengguna dalam bahasa natural
        - skip_visualization: jika True, skip step 6-7 (hanya sampai SQL execution)

        Return:
        - dict dengan struktur:
          {
            "intent": {...},
            "retrieval": {...},
            "selection": {...},
            "sql_plan": {...},
            "execution_results": {...},
            "visualization": {...},  # jika skip_visualization=False
            "pipeline_version": "v1-full",
            "status": "success" | "rejected" | "failed_*" | "no_data"
          }
        """
        result = {
            "pipeline_version": "v1-full",
            "user_query": user_query,
        }

        # Step 1: Intent Normalization
        print("\n=== Step 1: Intent Normalization ===")
        try:
            intent = self.intent_normalizer.normalize(user_query=user_query)
            result["intent"] = intent
            
            # Cek apakah query feasible
            if not intent.get("feasible", False):
                result["error"] = "Query tidak dapat dipenuhi: " + intent.get("reason_if_rejected", "Unknown reason")
                result["status"] = "rejected"
                return result
        except Exception as e:
            result["error"] = f"Intent normalization failed: {str(e)}"
            result["status"] = "failed_intent"
            return result

        # Step 2: Account Retrieval (RAG)
        print("\n=== Step 2: Account Retrieval (RAG) ===")
        try:
            candidates = retrieve_accounts(
                intent=intent,
                db_path=self.db_path,
                top_k=8,
            )
            result["retrieval"] = {
                "candidate_count": len(candidates),
                "candidates": candidates,
            }
            print(f"Retrieved {len(candidates)} candidate accounts")
        except Exception as e:
            result["error"] = f"Account retrieval failed: {str(e)}"
            result["status"] = "failed_retrieval"
            return result

        # Step 3: Account Selection
        print("\n=== Step 3: Account Selection ===")
        try:
            selection = self.account_selector.select_accounts(
                intent=intent,
                candidates=candidates,
            )
            result["selection"] = selection
            print(f"Selected {len(selection.get('selected_accounts', []))} accounts")
            
            if not selection.get("selected_accounts"):
                result["error"] = "Tidak ada akun yang terpilih: " + selection.get("notes_for_sql_planner", "")
                result["status"] = "no_accounts_selected"
                return result
        except Exception as e:
            result["error"] = f"Account selection failed: {str(e)}"
            result["status"] = "failed_selection"
            return result

        # Step 4: SQL Planning
        print("\n=== Step 4: SQL Planning ===")
        try:
            sql_plan = self.sql_planner.create_query(selection=selection)
            result["sql_plan"] = sql_plan
            print(f"Generated {len(sql_plan.get('sql_queries', []))} SQL queries")
        except Exception as e:
            result["error"] = f"SQL planning failed: {str(e)}"
            result["status"] = "failed_sql_planning"
            return result

        # Step 5: SQL Execution
        print("\n=== Step 5: SQL Execution ===")
        try:
            sql_queries = sql_plan.get("sql_queries", [])
            
            con = duckdb.connect(self.duckdb_path)
            execution_results = execute(con, sql_queries)
            con.close()
            
            result["execution_results"] = execution_results
            
            # Cek apakah ada hasil
            has_data = any(
                not res.get("error") and res.get("row_count", 0) > 0
                for res in execution_results.values()
            )
            
            if not has_data:
                result["warning"] = "Query berhasil dijalankan tetapi tidak mengembalikan data."
                result["status"] = "no_data"
                if skip_visualization:
                    return result
                # Lanjutkan ke visualization dengan data kosong akan error
        except Exception as e:
            result["error"] = f"SQL execution failed: {str(e)}"
            result["status"] = "failed_sql_execution"
            return result

        # Skip visualization jika diminta
        if skip_visualization:
            result["status"] = "success_no_viz"
            return result

        # Step 6: Vega Schema Planning
        print("\n=== Step 6: Vega Schema Planning ===")
        try:
            vega_schema = self.vega_planner.create_vega_schema(
                intent=intent,
                sql_plan=sql_plan,
                execution_results=execution_results,
            )
            result["vega_schema"] = vega_schema
            print("Vega schema generated successfully")
        except Exception as e:
            result["error"] = f"Vega schema planning failed: {str(e)}"
            result["status"] = "failed_vega_planning"
            return result

        # Step 7: Vega Schema Execution (Validation)
        print("\n=== Step 7: Vega Schema Validation ===")
        try:
            validated_vega = self.vega_executor.execute(vega_schema)
            result["visualization"] = validated_vega
            print("Vega schema validated successfully")
        except Exception as e:
            result["error"] = f"Vega schema validation failed: {str(e)}"
            result["status"] = "failed_vega_validation"
            return result

        result["status"] = "success"
        return result


def main():
    parser = argparse.ArgumentParser(
        description="Orchestrator pipeline APBD lengkap: Intent → RAG → Selection → SQL → Visualization."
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
        help="Skip visualization step (hanya sampai SQL execution).",
    )
    parser.add_argument(
        "--db-path",
        help="Path ke ChromaDB (default: ./backend/rag/chroma_db).",
    )
    parser.add_argument(
        "--duckdb-path",
        help="Path ke DuckDB (default: ./backend/warehouse/duckdb/apbd.duckdb).",
    )
    parser.add_argument(
        "--output",
        "-o",
        help="Path untuk menyimpan hasil ke file JSON (opsional).",
    )
    args = parser.parse_args()

    orch = Orchestrator(
        model_name=args.model,
        db_path=args.db_path,
        duckdb_path=args.duckdb_path,
    )
    
    print(f"\n{'='*70}")
    print(f"ORCHESTRATOR PIPELINE APBD")
    print(f"{'='*70}")
    print(f"Query: {args.query}")
    print(f"Model: {args.model}")
    print(f"{'='*70}\n")
    
    result = orch.run_pipeline(
        user_query=args.query,
        skip_visualization=args.skip_viz,
    )

    # Cetak ringkasan hasil
    print(f"\n{'='*70}")
    print(f"PIPELINE RESULT")
    print(f"{'='*70}")
    print(f"Status: {result.get('status', 'unknown')}")
    
    if "error" in result:
        print(f"Error: {result['error']}")
    
    if "warning" in result:
        print(f"Warning: {result['warning']}")
    
    if result.get("status") == "success":
        print("\n✓ Pipeline completed successfully!")
        
        # Print summary
        if "intent" in result:
            print(f"\n  Intent: {result['intent'].get('query_normalized', '')}")
        
        if "selection" in result:
            selected = result["selection"].get("selected_accounts", [])
            print(f"  Selected accounts: {len(selected)}")
            for acc in selected[:3]:  # Show first 3
                print(f"    - {acc.get('jalur', acc.get('base_id'))}")
        
        if "sql_plan" in result:
            queries = result["sql_plan"].get("sql_queries", [])
            print(f"  SQL queries: {len(queries)}")
        
        if "execution_results" in result:
            exec_res = result["execution_results"]
            success_count = sum(1 for r in exec_res.values() if not r.get("error"))
            print(f"  Query results: {success_count}/{len(exec_res)} queries successful")
        
        if "visualization" in result:
            print(f"  Visualization: ✓ Schema validated")
            narrative = result["visualization"].get("narrative", "")
            if narrative:
                print(f"  Narrative: {narrative[:100]}...")
    
    print(f"{'='*70}\n")

    # Save to file if requested
    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2, default=str)
        print(f"Results saved to: {output_path}\n")
    
    # Print full JSON result
    print("\n=== FULL JSON RESULT ===\n")
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
