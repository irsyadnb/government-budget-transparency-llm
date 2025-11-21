#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# File: ./backend/intent_normalizer_batch_test.py
#
# Fungsi:
# - Menjalankan sekumpulan kueri APBD (yang *seharusnya* feasible)
#   melalui IntentNormalizer.
# - Melaporkan mana yang ditandai feasible / tidak feasible.
# - Menyimpan hasil lengkap ke ./backend/temp/intent_normalizer_batch_results.json
#
# Cara pakai (dari direktori ./backend):
#   python intent_normalizer_batch_test.py
#

import json
from pathlib import Path
from typing import Any, Dict, List

from intent_normalizer import IntentNormalizer


# -------------------------------------------------------------------
# Kumpulan prompt untuk stress-test (semuanya *dianggap* wajar/feasible)
# -------------------------------------------------------------------
PROMPTS: List[str] = [
    # 1 – typo ringan, measure jelas, tahun & region jelas
    "tolong bandingkan belanja pegawai dan belanja modal per tahun ya.",

    # 2 – nama daerah ga baku, tahun jelas, mix bahasa
    "Trend PAD ari 2010 sampe 2020 dalam line chart, fokus ke lonjakan paling besar.",

    # 3 – SiLPA (istilah kadang bikin LLM bingung), tapi jelas APBD
    "SiLPA seluruh provinsi Indonesia tahun 2015-2024, tunjukkan top 5 provinsi dengan SiLPA rata-rata terbesar.",

    # 4 – pakai singkatan wilayah, tahun jelas
    "Belanja pegawai kab/kota di Kaltim, tampilkan rata-rata per kabupaten dan 5 tertinggi.",

    # 5 – hanya measure & operasi, tanpa tahun eksplisit (harusnya tetap feasible, nanti diisi default)
    "Perbandingan pendapatan daerah Jawa Barat dengan rata-rata nasional, garis tren multi-year.",

    # # 6 – pakai istilah kebijakan spesifik (BOS/BOSP), tapi tetap ruang APBD
    # "Belanja fungsi pendidikan yang terkait BOS/BOSP untuk provinsi di Jawa dan Sumatera, bandingkan share terhadap total belanja pendidikan.",

    # # 7 – pendapatan transfer, pulau non-mainstream, tahun jelas
    # "Pendapatan transfer pemerintah pusat ke provinsi di Sulawesi tahun 2012-2020, grafik garis per provinsi.",

    # # 8 – pakai nama lama/umum (Jakarta) bukan “Provinsi DKI Jakarta”
    # "Bandingkan pendapatan daerah Jakarta dan Jawa Barat 2015-2022, tampilkan growth year on year.",

    # # 9 – mix bahasa, measure spesifik bansos, kabur soal tahun (fallback penuh)
    # "Show trend belanja bansos all provinces in Indonesia as time series, highlight the latest 5 years.",

    # # 10 – fokus pembiayaan netto, multi-provinsi, multi-year
    # "Pembiayaan netto provinsi-provinsi di Kalimantan 2010-2020 dalam grafik garis, bandingkan antar provinsi.",

    # # 11 – kabupaten baru / nama panjang, potensi fuzzy match region
    # "Belanja modal Kab. Aceh Barat Daya dari pertama kali muncul di data sampai 2024, tampilkan tren dan rata-rata tahunan.",

    # # 12 – only pulau, no provinsi detail, tahun jelas
    # "Compare total belanja daerah Pulau Jawa vs luar Jawa periode 2008-2020, share Jawa terhadap nasional per tahun.",

    # # 13 – istilah teknis yang sering bikin LLM ragu tapi tetap APBD
    # "Analisis tren defisit atau surplus (selisih pendapatan dan belanja) untuk Provinsi Papua dan Papua Barat 2010-2020.",

    # # 14 – banyak measure + operasi, satu cerita tapi kompleks
    # "Bandingkan PAD, pendapatan transfer, dan belanja modal untuk provinsi di Sumatera tahun 2015-2023, tampilkan share masing-masing terhadap total pendapatan/belanja dan top 3 provinsi belanja modal 2020.",

    # # 15 – query sangat ‘user real’, agak berantakan tapi sah
    # "Gimana sih perbandingan gaji PNS (belanja pegawai) Jawa Barat sama Jawa Timur dari sebelum 2015 sampe sekarang, kasih grafik dan mana tahun paling jomplang."
]

# -------------------------------------------------------------------
# Utility
# -------------------------------------------------------------------
def run_batch_test() -> None:
    normalizer = IntentNormalizer()

    results: List[Dict[str, Any]] = []
    total = len(PROMPTS)
    feasible_count = 0
    infeasible_count = 0
    errors: List[Dict[str, Any]] = []

    for idx, query in enumerate(PROMPTS, start=1):
        print(f"\n=== [{idx}/{total}] =======================================")
        print(f"Query: {query}")
        try:
            intent = normalizer.normalize(query)
        except Exception as e:
            print(f"  ERROR memanggil IntentNormalizer: {e}")
            errors.append(
                {
                    "index": idx,
                    "query": query,
                    "error": str(e),
                }
            )
            continue

        feasible = bool(intent.get("feasible"))
        reason = intent.get("reason_if_rejected") or ""
        retrieval_embedding_text = intent.get("retrieval_embedding_text") or ""
        retrieval_hint = intent.get("retrieval_hint") or ""

        if feasible:
            feasible_count += 1
            status = "FEASIBLE"
        else:
            infeasible_count += 1
            status = "NOT FEASIBLE"

        print(f"  Status   : {status}")
        if not feasible:
            print(f"  Reason   : {reason}")
        print(f"  Embed    : {retrieval_embedding_text}")
        print(f"  Hint     : {retrieval_hint}")

        results.append(
            {
                "index": idx,
                "query": query,
                "feasible": feasible,
                "reason_if_rejected": reason,
                "retrieval_embedding_text": retrieval_embedding_text,
                "retrieval_hint": retrieval_hint,
                "raw_intent": intent,
            }
        )

    # ----------------------------------------------------------------
    # Ringkasan
    # ----------------------------------------------------------------
    print("\n============================================================")
    print("RINGKASAN")
    print("============================================================")
    print(f"Total prompt     : {total}")
    print(f"Feasible         : {feasible_count}")
    print(f"Not feasible     : {infeasible_count}")
    print(f"Errors (exception): {len(errors)}")

    if infeasible_count > 0:
        print("\n--- Detail yang NOT FEASIBLE --------------------------------")
        for r in results:
            if not r["feasible"]:
                print(f"[#{r['index']}] {r['query']}")
                print(f"  Reason: {r['reason_if_rejected']}\n")

    if errors:
        print("\n--- Prompt yang ERROR saat normalisasi ----------------------")
        for e in errors:
            print(f"[#{e['index']}] {e['query']}")
            print(f"  Error: {e['error']}\n")

    # Simpan ke ./backend/temp/intent_normalizer_batch_results.json
    this_file = Path(__file__).resolve()
    temp_dir = this_file.parent / "temp"
    temp_dir.mkdir(parents=True, exist_ok=True)
    out_path = temp_dir / "intent_normalizer_batch_results.json"
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nHasil lengkap disimpan ke: {out_path}")


if __name__ == "__main__":
    run_batch_test()
