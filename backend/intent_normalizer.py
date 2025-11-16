#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# File: ./backend/intent_normalizer.py
#
# Fungsi:
# - Memanggil LLM Gemini (gemini-2.5-flash-lite) untuk:
#     1) Membersihkan typo dan ambiguitas kueri pengguna.
#     2) Mengecek apakah permintaan bisa dipenuhi oleh prototipe visualisasi APBD.
#     3) Menghasilkan intent JSON dengan struktur longgar (lax) namun terkontrol.
#     4) Memberikan:
#          (a) teks yang akan di-embed untuk RAG (`retrieval_embedding_text`),
#          (b) hint retrieval singkat (`retrieval_hint`).
# - Menggunakan dokumen aturan + skema intent dari:
#     ./external_knowledge/intent_normalizer_context.md
#
# Aturan penolakan:
# - Query yang di luar scope sistem → harus `feasible = false`.
# - Query terlalu ambigu → harus `feasible = false`.
# - Query terlalu sedikit konteks (tidak jelas tahun/wilayah/measure) → harus `feasible = false`.
# - Jika `feasible = false`, wajib memberikan alasan di `reason_if_rejected`.
#
# Cara pakai (tidak langsung):
#   - Biasanya dipanggil oleh:
#       - orchestrator.py
#       - intent_normalizer_test.py
#
# Prasyarat:
#   pip install google-genai python-dotenv
#   dan set:
#     GOOGLE_API_KEY=...   (di .env atau environment)

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from google import genai


def _load_rules_md() -> str:
    """
    Membaca dokumen aturan intent normalizer dari:
      ./external_knowledge/intent_normalizer_context.md

    Lokasi project diasumsikan:
      ./backend/intent_normalizer.py
      ./external_knowledge/intent_normalizer_context.md
    """
    this_file = Path(__file__).resolve()
    project_root = this_file.parent  # naik dari ./backend → root
    rules_path = project_root / "external_knowledge" / "intent_normalizer_context.md"

    if not rules_path.exists():
        raise FileNotFoundError(
            f"Rules MD untuk intent normalizer tidak ditemukan: {rules_path}"
        )

    return rules_path.read_text(encoding="utf-8")


class IntentNormalizer:
    """
    Pembungkus pemanggilan Gemini untuk normalisasi intent.

    Input:
    - user_query (string bahasa alami)

    Output:
    - intent (dict) sesuai skema di intent_normalizer_context.md, dengan jaminan tambahan:
      - Memiliki field:
        - query_original
        - query_normalized
        - feasible (bool)
        - reason_if_rejected (string, boleh kosong jika feasible = true)
        - retrieval_embedding_text (string; tidak boleh kosong)
        - retrieval_hint (string; tidak boleh kosong)
      - Jika intent terlalu kosong/ambigu:
        - dipaksa menjadi feasible = false dengan alasan generik.
    """

    def __init__(self, model_name: str = "gemini-2.5-flash-lite"):
        load_dotenv()

        api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError(
                "GOOGLE_API_KEY atau GEMINI_API_KEY tidak ditemukan. "
                "Set environment variable atau gunakan file .env."
            )

        self.client = genai.Client(api_key=api_key)
        self.model_name = model_name
        self.rules_text = _load_rules_md()

    def _build_prompt(self, user_query: str) -> str:
        """
        Menyusun prompt gabungan:

        - rules_text: berisi:
          - scope sistem
          - kriteria penerimaan/penolakan
          - skema JSON intent
          - contoh accepted/rejected
        - blok khusus yang menandai kueri pengguna.

        Instruksi eksplisit:
        - hanya mengembalikan satu JSON object,
        - tidak membungkus dalam markdown/backticks.
        """
        bridge = """
==============================
USER QUERY (KUERI PENGGUNA)
==============================

Di bawah ini adalah kueri asli dari pengguna. Gunakan dokumen aturan di atas
sebagai referensi. Bersihkan typo/ambiguitas seperlunya, tetapkan apakah
permintaan DIDUKUNG atau DITOLAK oleh prototipe, dan kembalikan SATU objek
JSON yang valid mengikuti skema intent yang sudah didefinisikan.

Kueri:
"""
        tail = """

==============================
OUTPUT YANG DIHARAPKAN
==============================

Kembalikan HANYA SATU objek JSON:
- TANPA teks lain,
- TANPA markdown,
- TANPA ```.

Jika permintaan tidak bisa dipenuhi, set:
- `feasible = false`
- isi `reason_if_rejected` dengan alasan yang jelas.

Selalu isi:
- `retrieval_embedding_text` (teks yang akan di-embed untuk RAG),
- `retrieval_hint` (ringkasan singkat untuk retrieval).

JSON:
"""
        return self.rules_text + bridge + user_query + tail

    def _extract_json(self, raw_text: str) -> Dict[str, Any]:
        """
        Mencoba mengekstrak JSON dari teks balasan LLM.

        - Menghapus backticks jika LLM masih nekat mengirim ```json ... ```
        - Mengambil substring dari '{' pertama sampai '}' terakhir
        - Melempar ValueError jika gagal parse
        """
        text = raw_text.strip()

        # Hilangkan block markdown ``` jika ada
        if text.startswith("```"):
            text = re.sub(r"^```[a-zA-Z0-9_+-]*", "", text).strip()
            if text.endswith("```"):
                text = text[: -3].strip()

        # Ambil dari { pertama sampai } terakhir sebagai JSON candidate
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise ValueError(f"Tidak ditemukan JSON yang valid dalam respons LLM: {text!r}")

        json_str = text[start : end + 1]

        return json.loads(json_str)

    # ------------------------------------------------------------------
    # POST-PROCESSING: memastikan intent konsisten dengan prototipe
    # ------------------------------------------------------------------

    @staticmethod
    def _ensure_string(d: Dict[str, Any], key: str, default: str = "") -> str:
        val = d.get(key)
        if val is None:
            d[key] = default
            return default
        if not isinstance(val, str):
            d[key] = str(val)
            return d[key]
        return val

    @staticmethod
    def _get_nested(d: Dict[str, Any], path: List[str], default: Any = None) -> Any:
        cur = d
        for k in path:
            if not isinstance(cur, dict) or k not in cur:
                return default
            cur = cur[k]
        return cur

    def _is_too_vague(self, intent: Dict[str, Any]) -> bool:
        """
        Heuristik minimum: intent dianggap terlalu kabur/jarang isi jika:
        - measures kosong
        - dan tidak ada region eksplisit
        - dan tidak ada from_year/to_year
        - dan operations kosong
        """
        measures = intent.get("measures") or []
        operations = intent.get("operations") or []

        time = intent.get("time") or {}
        from_year = time.get("from_year")
        to_year = time.get("to_year")

        regions = intent.get("regions") or {}
        inc_pulau = regions.get("include_pulau") or []
        inc_prov = regions.get("include_provinsi") or []
        inc_nama = regions.get("include_namapemda") or []

        no_measures = len(measures) == 0
        no_regions = len(inc_pulau) == 0 and len(inc_prov) == 0 and len(inc_nama) == 0
        no_time = from_year is None and to_year is None
        no_ops = len(operations) == 0

        return no_measures and no_regions and no_time and no_ops

    def _build_retrieval_fallbacks(self, intent: Dict[str, Any]) -> None:
        """
        Jika LLM tidak mengisi retrieval_embedding_text / retrieval_hint,
        kita isi fallback sederhana berdasarkan field lain.

        - retrieval_embedding_text:
          - prefer query_normalized, fallback ke query_original.
        - retrieval_hint:
          - kumpulan measures, account_hints, regions, dan rentang tahun yang diringkas.
        """
        qe = self._ensure_string(intent, "query_original", "")
        qn = self._ensure_string(intent, "query_normalized", qe or "")

        # retrieval_embedding_text
        emb_text = intent.get("retrieval_embedding_text")
        if not isinstance(emb_text, str) or not emb_text.strip():
            # Gunakan query_normalized + beberapa kata kunci penting
            parts = [qn]

            # Tambah nama measures dan hints akun
            measures = intent.get("measures") or []
            for m in measures:
                if not isinstance(m, dict):
                    continue
                name = m.get("name")
                if name:
                    parts.append(str(name))
                hints = m.get("account_hints") or []
                for h in hints:
                    parts.append(str(h))

            # Tambah informasi wilayah & tahun (kalimat kecil)
            time = intent.get("time") or {}
            from_year = time.get("from_year")
            to_year = time.get("to_year")
            regions = intent.get("regions") or {}
            inc_pulau = regions.get("include_pulau") or []
            inc_prov = regions.get("include_provinsi") or []
            inc_nama = regions.get("include_namapemda") or []

            if from_year or to_year:
                parts.append(f"periode {from_year or ''}-{to_year or ''}")
            if inc_pulau:
                parts.append("pulau: " + ", ".join(map(str, inc_pulau)))
            if inc_prov:
                parts.append("provinsi: " + ", ".join(map(str, inc_prov)))
            if inc_nama:
                parts.append("pemda: " + ", ".join(map(str, inc_nama)))

            emb_text = " ; ".join(p for p in parts if p)
            intent["retrieval_embedding_text"] = emb_text

        # retrieval_hint
        hint = intent.get("retrieval_hint")
        if not isinstance(hint, str) or not hint.strip():
            measures = intent.get("measures") or []
            time = intent.get("time") or {}
            from_year = time.get("from_year")
            to_year = time.get("to_year")
            regions = intent.get("regions") or {}
            inc_pulau = regions.get("include_pulau") or []
            inc_prov = regions.get("include_provinsi") or []
            level = regions.get("level")

            measure_names = [str(m.get("name")) for m in measures if isinstance(m, dict) and m.get("name")]
            parts_hint = []
            if measure_names:
                parts_hint.append("measures: " + ", ".join(measure_names))
            if from_year or to_year:
                parts_hint.append(f"years: {from_year or ''}-{to_year or ''}")
            if inc_pulau:
                parts_hint.append("pulau: " + ", ".join(map(str, inc_pulau)))
            if inc_prov:
                parts_hint.append("provinsi: " + ", ".join(map(str, inc_prov)))
            if level:
                parts_hint.append(f"region_level: {level}")

            intent["retrieval_hint"] = " | ".join(parts_hint) if parts_hint else qn

    def _postprocess_intent(self, intent: Dict[str, Any]) -> Dict[str, Any]:
        """
        Memberi jaminan minimal agar intent:
        - Memiliki field 'feasible' (bool).
        - Menolak query yang terlalu kabur dengan alasan generik.
        - Selalu punya retrieval_embedding_text dan retrieval_hint non-kosong.
        - Jika feasible = false dan alasan kosong → isi alasan default.
        """
        if not isinstance(intent, dict):
            raise ValueError(f"Respons LLM bukan JSON object: {intent!r}")

        # Pastikan field dasar ada dan bertipe benar
        self._ensure_string(intent, "query_original", "")
        self._ensure_string(intent, "query_normalized", intent["query_original"])

        feasible = intent.get("feasible")
        if not isinstance(feasible, bool):
            # Jika LLM tidak memberi nilai boolean, treat sebagai false
            feasible = False
            intent["feasible"] = False

        reason = self._ensure_string(intent, "reason_if_rejected", "")

        # Deteksi intent terlalu kabur meskipun LLM bilang feasible = true
        if feasible and self._is_too_vague(intent):
            feasible = False
            intent["feasible"] = False
            reason = reason or "Query terlalu umum/ambigu dan tidak menyebut waktu, wilayah, atau jenis nilai APBD yang jelas."
            intent["reason_if_rejected"] = reason

        # Jika feasible = false tapi alasan kosong → isi alasan default
        if not feasible and not reason.strip():
            intent["reason_if_rejected"] = (
                "Query tidak dapat dipenuhi oleh prototipe (di luar ruang lingkup APBD, terlalu ambigu, atau "
                "terlalu sedikit konteks tentang tahun/wilayah/akun)."
            )

        # Bangun fallback retrieval_* jika belum diisi
        self._build_retrieval_fallbacks(intent)

        # Pastikan retrieval_* non-kosong (hard guarantee)
        if not intent.get("retrieval_embedding_text"):
            intent["retrieval_embedding_text"] = intent.get("query_normalized") or intent.get("query_original") or ""
        if not intent.get("retrieval_hint"):
            intent["retrieval_hint"] = intent.get("query_normalized") or intent.get("query_original") or ""

        return intent

    # ------------------------------------------------------------------
    # ENTRYPOINT
    # ------------------------------------------------------------------

    def normalize(self, user_query: str) -> Dict[str, Any]:
        """
        Endpoint utama:

        - Menyusun prompt
        - Memanggil Gemini
        - Meng-parse JSON intent
        - Post-processing:
          - penolakan query yang terlalu kabur,
          - pengisian retrieval_embedding_text dan retrieval_hint.

        Jika terjadi error parsing JSON:
        - Melempar Exception agar caller (orchestrator/test) bisa menangani.
        """
        prompt = self._build_prompt(user_query=user_query)

        resp = self.client.models.generate_content(
            model=self.model_name,
            contents=prompt,
        )

        # google-genai biasanya menyediakan .text sebagai gabungan semua parts
        raw_text = getattr(resp, "text", None)
        if not raw_text:
            # fallback defensif: coba ambil dari candidates kalau ada
            try:
                parts = []
                for p in resp.candidates[0].content.parts:
                    if hasattr(p, "text") and p.text:
                        parts.append(p.text)
                raw_text = "\n".join(parts).strip()
            except Exception as e:  # pragma: no cover - defensive
                raise RuntimeError(f"Tidak bisa mengekstrak teks dari respons Gemini: {e}")

        intent = self._extract_json(raw_text)
        intent = self._postprocess_intent(intent)
        return intent
