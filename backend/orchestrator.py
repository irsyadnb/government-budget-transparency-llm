#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# File: ./backend/orchestrator.py
#
# Fungsi:
# - Menjadi "pipa utama" (pipeline) yang akan nanti memanggil:
#     1) Intent normalizer (LLM)
#     2) RAG akun APBD
#     3) SQL planner + eksekusi DuckDB
#     4) Generator Vega + narasi
#
# Untuk saat ini:
# - Hanya menghubungkan query pengguna → IntentNormalizer → cetak intent JSON.
#
# Cara pakai (dari root project):
#   python ./backend/orchestrator.py --query "teks kueri ..."
#
# Catatan:
# - Pipeline ini dipisah dari app.py (misalnya FastAPI/Flask) agar mudah dites
#   dan bisa dipanggil dari berbagai lingkungan (CLI, API, batch, dsb).

import argparse
import json
from typing import Any, Dict

from intent_normalizer import IntentNormalizer


class Orchestrator:
    """
    Orchestrator pipeline tingkat tinggi.

    Ke depan:
    - Step 1: IntentNormalizer → intent_json
    - Step 2: RAG akun (Chroma) → account_candidates
    - Step 3: SQL planner → sql_plan
    - Step 4: DuckDB executor → result_sets
    - Step 5: Vega + narasi → chart_spec + summary

    Untuk sekarang: hanya Step 1.
    """

    def __init__(self, model_name: str = "gemini-2.5-flash-lite"):
        self.intent_normalizer = IntentNormalizer(model_name=model_name)

    def run_pipeline(self, user_query: str) -> Dict[str, Any]:
        """
        Menjalankan pipeline dari natural language query.

        Saat ini:
        - Hanya:
          user_query → intent_normalizer → intent_json

        Return:
        - dict dengan key minimal:
          {
            "intent": {...},
            "pipeline_version": "v0-intent-only"
          }
        """
        intent = self.intent_normalizer.normalize(user_query=user_query)

        return {
            "intent": intent,
            "pipeline_version": "v0-intent-only",
        }


def main():
    parser = argparse.ArgumentParser(
        description="Orchestrator pipeline APBD (sementara: hanya intent normalizer)."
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
        help="Nama model Gemini yang digunakan untuk intent normalizer.",
    )
    args = parser.parse_args()

    orch = Orchestrator(model_name=args.model)
    result = orch.run_pipeline(args.query)

    # Cetak hasil intent dalam bentuk JSON rapi
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
