#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# File: ./backend/rag/account_selector.py
#
# Fungsi:
# - Menggunakan intent JSON (hasil IntentNormalizer) dan hasil retrieval akun
#   (hasil retrieve_accounts) untuk memilih akun-akun APBD yang paling relevan.
# - Memanggil LLM (gemini-2.5-flash-lite) untuk:
#     * memetakan intent → akun-akun yang dipakai,
#     * memberikan alasan pemilihan tiap akun,
#     * memberikan catatan ringkas untuk perencana SQL di tahap berikutnya.
#
# Prinsip:
# - TIDAK boleh menciptakan akun baru; hanya boleh memilih dari daftar kandidat.
# - base_id yang dipakai harus persis salah satu dari candidates[*]["base_id"].
# - Field teknis (kode_unik, kategori, level, versi, jalur, nilai_di_basis_data)
#   di-output akhir dipastikan konsisten dengan metadata kandidat (bukan versi LLM).
#
# Output utama (dict):
# {
#   "query_original": str,
#   "query_normalized": str,
#   "selection_strategy": "strict" | "fallback",
#   "selected_accounts": [
#       {
#           "base_id": str,
#           "kode_unik": str,
#           "kategori": str,
#           "level": str,
#           "versi": str,
#           "jalur": str,
#           "nilai_di_basis_data": str | null,
#           "role": "primary" | "secondary" | "context",
#           "reason": str
#       },
#       ...
#   ],
#   "notes_for_sql_planner": str,
#   "all_candidate_base_ids": [ ... ]
# }
#

import json
import os
import re
from typing import Any, Dict, List

from dotenv import load_dotenv
from google import genai


class AccountSelector:
    """
    Kelas pembungkus pemanggilan LLM untuk memilih akun-akun APBD
    dari hasil RAG (retrieve_accounts).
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

    def _build_prompt(self, intent: Dict[str, Any], candidates: List[Dict[str, Any]]) -> str:
        intent_json = json.dumps(intent, ensure_ascii=False, indent=2)
        candidates_json = json.dumps(candidates, ensure_ascii=False, indent=2)

        instructions = f"""
Anda adalah asisten teknis yang bertugas MEMILIH akun-akun APBD dari daftar kandidat
yang diberikan. Anda bekerja di tengah pipeline:

  natural language → INTENT JSON → RAG akun → PEMILIHAN AKUN → query planner SQL.

Data yang Anda miliki:
1) INTENT JSON hasil normalisasi (apa yang sebenarnya diminta pengguna).
2) Daftar CANDIDATE_ACCOUNTS dari RAG, masing-masing berisi:
   - base_id   : mis. "APBD:2025:511"
   - kode_unik : mis. "511"
   - kategori  : "Pendapatan" | "Belanja" | "Pembiayaan"
   - level     : "1" | "2" | "3"
   - versi
   - jalur     : teks hierarki, mis. "5. Belanja › 51. Belanja Pegawai › 511. Belanja Pegawai"
   - document  : ringkasan/augmentasi definisi akun
   - metadata  : metadata tambahan; bisa memuat nilai_di_basis_data (label di basis data)

TUGAS ANDA:
- BACA intent dan daftar kandidat.
- PILIH akun-akun yang paling relevan dengan yang diminta pengguna.
- SETIAP akun yang dipilih harus memiliki:
  - base_id yang PERSIS salah satu dari CANDIDATE_ACCOUNTS[*].base_id
  - alasan singkat dan jelas mengapa akun itu dipakai untuk intent tersebut.
- Boleh memilih lebih dari satu akun (mis. user minta belanja pegawai dan belanja modal).
- Jika tidak ada akun yang benar-benar cocok untuk suatu bagian intent, Anda boleh TIDAK
  memilih akun apa pun untuk bagian itu dan jelaskan di notes_for_sql_planner.

BATASAN PENTING:
- JANGAN membuat akun baru, JANGAN mengarang base_id atau kode_unik.
- JANGAN mengubah nilai teknis kandidat (kode_unik, kategori, level, versi, jalur).
- Anda BOLEH mengusulkan peran (role) untuk akun:
  - "primary"   : akun inti yang diminta eksplisit oleh user,
  - "secondary" : akun yang penting sebagai pembanding/komponen utama,
  - "context"   : akun tambahan jika sangat relevan untuk konteks analisis.

SKEMA JSON OUTPUT YANG DIINGINKAN (SATU OBJEK SAJA):

{{
  "query_original": string,
  "query_normalized": string,
  "selection_strategy": "strict" | "fallback",

  "selected_accounts": [
    {{
      "base_id": string,          // HARUS ada di CANDIDATE_ACCOUNTS.base_id
      "kode_unik": string,        // salin dari kandidat yang sama
      "kategori": string,         // salin dari kandidat yang sama
      "level": string,            // salin dari kandidat yang sama
      "versi": string,            // salin dari kandidat yang sama
      "jalur": string,            // salin dari kandidat yang sama
      "nilai_di_basis_data": string | null,  // jika ada di metadata, jika tidak bisa null
      "role": "primary" | "secondary" | "context",
      "reason": string
    }}
  ],

  "notes_for_sql_planner": string,
  "all_candidate_base_ids": [string]
}}

ATURAN TAMBAHAN:
- Gunakan "selection_strategy" = "strict" jika pemetaan jelas dan langsung.
- Gunakan "selection_strategy" = "fallback" jika hasil masih agak ragu/kompromi.
- Jika menurut Anda tidak ada akun yang cocok:
  - set selected_accounts = [],
  - jelaskan alasannya di notes_for_sql_planner.
- Jika ada beberapa akun dengan NAMA AKUN yang sama pada level berbeda
  (misalnya "51. Belanja Pegawai" di level 2 dan "511. Belanja Pegawai" di level 3),
  PILIH akun dengan level paling rinci (level angka terbesar / jalur paling dalam)
  dan abaikan yang lebih kasar.


FORMAT KELUARAN:
- Kembalikan HANYA SATU objek JSON.
- TANPA penjelasan di luar JSON.
- TANPA blok ```.

==============================
INTENT JSON
==============================
{intent_json}

==============================
CANDIDATE_ACCOUNTS
==============================
{candidates_json}

==============================
OUTPUT JSON
==============================

Hanya tulis satu objek JSON sesuai skema di atas:
"""
        return instructions

    @staticmethod
    def _extract_json(raw_text: str) -> Dict[str, Any]:
        text = raw_text.strip()

        if text.startswith("```"):
            text = re.sub(r"^```[a-zA-Z0-9_+-]*", "", text).strip()
            if text.endswith("```"):
                text = text[: -3].strip()

        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise ValueError(f"Tidak ditemukan JSON valid dalam respons LLM: {text!r}")

        json_str = text[start : end + 1]
        return json.loads(json_str)

    def _sanitize_selection(
        self,
        raw_selection: Dict[str, Any],
        intent: Dict[str, Any],
        candidates: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        if not isinstance(raw_selection, Dict):
            raise ValueError("Selection result dari LLM bukan objek JSON.")

        # Map base_id → kandidat
        by_base_id: Dict[str, Dict[str, Any]] = {}
        candidate_base_ids: List[str] = []
        for c in candidates:
            base_id = str(c.get("base_id") or "")
            if not base_id:
                continue
            by_base_id[base_id] = c
            candidate_base_ids.append(base_id)

        # Paksa query_original/query_normalized mengikuti intent
        raw_selection["query_original"] = intent.get("query_original") or intent.get("query_normalized") or ""
        raw_selection["query_normalized"] = intent.get("query_normalized") or intent.get("query_original") or ""

        strategy = raw_selection.get("selection_strategy")
        if strategy not in ("strict", "fallback"):
            raw_selection["selection_strategy"] = "strict"

        selected_raw = raw_selection.get("selected_accounts") or []
        if not isinstance(selected_raw, list):
            selected_raw = []

        sanitized_selected: List[Dict[str, Any]] = []

        for item in selected_raw:
            if not isinstance(item, dict):
                continue
            base_id = str(item.get("base_id") or "").strip()
            if not base_id:
                continue

            cand = by_base_id.get(base_id)
            if not cand:
                # LLM memilih base_id yang tidak ada di kandidat → abaikan
                continue

            meta = cand.get("metadata") or {}
            kode_unik = meta.get("kode_unik") or cand.get("kode_unik")
            kategori = meta.get("kategori") or cand.get("kategori")
            level = meta.get("level") or cand.get("level")
            versi = meta.get("versi") or cand.get("versi")
            jalur = meta.get("jalur") or cand.get("jalur")

            # <-- NILAI DI BASIS DATA DIAMBIL DI SINI -->
            nilai_basis = (
                meta.get("nilai_di_basis_data")
                or meta.get("account_key")
                or cand.get("nilai_di_basis_data")
                or cand.get("account_key")
                or kode_unik  # fallback terakhir
            )

            role = item.get("role") or "primary"
            if role not in ("primary", "secondary", "context"):
                role = "primary"

            reason = str(item.get("reason") or "").strip()

            sanitized_selected.append(
                {
                    "base_id": base_id,
                    "kode_unik": kode_unik,
                    "kategori": kategori,
                    "level": level,
                    "versi": versi,
                    "jalur": jalur,
                    "nilai_di_basis_data": nilai_basis,
                    "role": role,
                    "reason": reason,
                }
            )

        # --- DEDUP NAMA AKUN LINTAS LEVEL: pilih level paling rinci ---
        def _leaf_name_from_jalur(jalur_str: str) -> str:
            if not jalur_str:
                return ""
            # Ambil segmen terakhir setelah "›"
            seg = jalur_str.split("›")[-1].strip()
            # Buang prefix kode numerik + titik, mis "511. Belanja Pegawai" → "Belanja Pegawai"
            return re.sub(r"^\d+\.?\s*", "", seg)

        grouped: Dict[tuple, Dict[str, Any]] = {}

        def _level_value(item: Dict[str, Any]) -> int:
            try:
                return int(str(item.get("level") or "0"))
            except ValueError:
                return 0

        for item in sanitized_selected:
            leaf_name = _leaf_name_from_jalur(item.get("jalur") or "")
            kategori = item.get("kategori") or ""
            key = (leaf_name, kategori)

            existing = grouped.get(key)
            if not existing:
                grouped[key] = item
                continue

            # Pilih yang lebih spesifik: level lebih besar, kalau sama lihat panjang jalur
            cur_level = _level_value(item)
            prev_level = _level_value(existing)

            if cur_level > prev_level:
                grouped[key] = item
            elif cur_level == prev_level:
                if len(item.get("jalur") or "") > len(existing.get("jalur") or ""):
                    grouped[key] = item

        sanitized_selected = list(grouped.values())
        # --- END DEDUP ---

        raw_selection["selected_accounts"] = sanitized_selected
        raw_selection["all_candidate_base_ids"] = candidate_base_ids

        notes = raw_selection.get("notes_for_sql_planner")
        if not isinstance(notes, str):
            raw_selection["notes_for_sql_planner"] = ""

        return raw_selection


    def select_accounts(
        self,
        intent: Dict[str, Any],
        candidates: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        if not candidates:
            return {
                "query_original": intent.get("query_original") or intent.get("query_normalized") or "",
                "query_normalized": intent.get("query_normalized") or intent.get("query_original") or "",
                "selection_strategy": "fallback",
                "selected_accounts": [],
                "notes_for_sql_planner": "Tidak ada kandidat akun dari RAG; query planner tidak dapat memetakan akun.",
                "all_candidate_base_ids": [],
            }

        prompt = self._build_prompt(intent=intent, candidates=candidates)

        resp = self.client.models.generate_content(
            model=self.model_name,
            contents=prompt,
        )

        raw_text = getattr(resp, "text", None)
        if not raw_text:
            try:
                parts = []
                for p in resp.candidates[0].content.parts:
                    if hasattr(p, "text") and p.text:
                        parts.append(p.text)
                raw_text = "\n".join(parts).strip()
            except Exception as e:
                raise RuntimeError(f"Tidak dapat mengekstrak teks dari respons Gemini: {e}")

        raw_selection = self._extract_json(raw_text)
        selection = self._sanitize_selection(raw_selection, intent, candidates)
        return selection
