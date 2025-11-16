#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# File: ./backend/account_retriever_test.py
#
# Fungsi:
# - Sanity test end-to-end untuk dua tahap awal:
#     1) Intent normalizer (clean + intent JSON).
#     2) Account retriever (RAG akun APBD di Chroma).
#
# Alur:
#   - Terima kueri bahasa alami lewat argumen CLI.
#   - Panggil IntentNormalizer.normalize(query) → intent JSON.
#   - Jika intent.feasible == False → cetak alasan dan berhenti.
#   - Jika feasible:
#       - panggil retrieve_accounts(intent) dari rag.account_retriever.
#       - cetak hasil top akun yang ditemukan (kode, kategori, jalur, distance).
#
# Cara pakai:
#   cd ./backend
#   python account_retriever_test.py \
#       --query "Bandingkan belanja pegawai antara pulau Jawa dan Sumatera untuk 2019-2024."
#   (pastikan:
#     - .env berisi GOOGLE_API_KEY atau GEMINI_API_KEY
#     - ChromaDB akun sudah terisi di ./backend/rag/chroma_db)
#

import argparse
from typing import Any, Dict, List

from intent_normalizer import IntentNormalizer
from rag.account_retriever import retrieve_accounts


def run_test(query: str, top_k: int = 8) -> None:
    """
    Menjalankan satu siklus:
    - normalisasi intent
    - jika feasible → RAG akun
    - cetak hasil ringkas ke stdout
    """
    print("=== QUERY PENGGUNA ===")
    print(query)
    print()

    # 1) Normalisasi intent
    normalizer = IntentNormalizer()
    intent: Dict[str, Any] = normalizer.normalize(query)

    print("=== INTENT NORMALIZED (RINGKAS) ===")
    print(f"feasible           : {intent.get('feasible')}")
    print(f"reason_if_rejected : {intent.get('reason_if_rejected')}")
    print(f"query_original     : {intent.get('query_original')}")
    print(f"query_normalized   : {intent.get('query_normalized')}")
    print(f"retrieval_embedding_text : {intent.get('retrieval_embedding_text')}")
    print(f"retrieval_hint            : {intent.get('retrieval_hint')}")
    print()

    # Jika tidak feasible, berhenti di sini
    if not intent.get("feasible"):
        print("Intent tidak feasible menurut normalizer, RAG akun tidak dijalankan.")
        return

    # 2) RAG akun berdasarkan intent
    print("=== RAG AKUN (ACCOUNT RETRIEVER) ===")
    results: List[Dict[str, Any]] = retrieve_accounts(intent, top_k=top_k)

    if not results:
        print("Tidak ada akun yang ditemukan oleh retriever.")
        return

    for idx, r in enumerate(results, start=1):
        print(
            f"{idx:>2}. base_id={r['base_id']} "
            f"dist={r['distance']:.4f} "
            f"[{r.get('kategori')}] kode={r.get('kode_unik')} lvl={r.get('level')} versi={r.get('versi')}"
        )
        print(f"    jalur   : {r.get('jalur')}")
        snippet = (r.get("document") or "")
        snippet = (snippet[:220] + "…") if len(snippet) > 220 else snippet
        print(f"    doc     : {snippet}")
        print()


def main():
    ap = argparse.ArgumentParser(
        description="Sanity test untuk intent_normalizer + account_retriever (RAG akun APBD)."
    )
    ap.add_argument(
        "--query",
        required=True,
        help="Kueri bahasa alami pengguna, misalnya: "
             "'Bandingkan belanja pegawai antara pulau Jawa dan Sumatera 2019-2024.'",
    )
    ap.add_argument(
        "--k",
        type=int,
        default=8,
        help="Top-k awal dari RAG akun (default: 8).",
    )
    args = ap.parse_args()

    run_test(query=args.query, top_k=args.k)


if __name__ == "__main__":
    main()
