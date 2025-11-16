#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# File: ./backend/intent_normalizer_test.py
#
# Fungsi:
# - Menjadi "sanity test" untuk IntentNormalizer.
# - Mengirim satu kueri yang:
#     - menuntut (banyak permintaan sekaligus),
#     - mengandung typo dan ambiguitas,
#     - menyentuh beberapa region dan akun sekaligus.
#
# Cara pakai (dari root project):
#   python ./backend/intent_normalizer_test.py
#
# atau dengan argumen kueri custom:
#   python ./backend/intent_normalizer_test.py --query "kueri kamu sendiri"
#
# Harapan:
# - Program mencetak intent JSON yang sudah rapi dan bisa dijadikan input
#   untuk tahap RAG + SQL planner.

import argparse
import json

from intent_normalizer import IntentNormalizer


def default_stress_query() -> str:
    """
    Kueri "all-encompassing" untuk menguji IntentNormalizer semaksimal mungkin.
    Ciri:
    - Minta beberapa akun sekaligus (belanja pegawai, belanja modal, pendapatan)
    - Multi-region (pulau Jawa vs Sumatera, dengan pengecualian satu provinsi)
    - Rentang tahun panjang dengan typo
    - Minta share, komparasi, dan top-N
    """
    return (
        "tolong bandingkan belanja pegawai dan blnja modal serta pendapatan "
        "untuk pulau jawa vs sumatra periode 2015-24, "
        "tampilkan share belanja pegawai dan modal thdp total belanja per taun, "
        "plus top 3 provinsi berdasar belanja modal tahun 2020, "
        "fokus ke realisai aja bkn anggaran. "
        "jawa barat jangan digabung sama dki jakrta, "
        "dan kalau ada data yg bolong tolong tandai di hasil nanti."
    )


def main():
    parser = argparse.ArgumentParser(
        description="Sanity test untuk IntentNormalizer (Gemini)."
    )
    parser.add_argument(
        "--query",
        "-q",
        help="Kueri custom untuk dites. Jika kosong, pakai kueri stress default.",
    )
    parser.add_argument(
        "--model",
        default="gemini-2.5-flash-lite",
        help="Nama model Gemini yang digunakan.",
    )
    args = parser.parse_args()

    query = args.query or default_stress_query()
    print("=== Kueri yang dikirim ke IntentNormalizer ===")
    print(query)
    print("")

    normalizer = IntentNormalizer(model_name=args.model)
    intent = normalizer.normalize(user_query=query)

    print("=== Intent JSON hasil normalisasi ===")
    print(json.dumps(intent, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
