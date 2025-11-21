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
#     4) Menyiapkan teks untuk satu kali RAG akun APBD:
#          (a) `retrieval_embedding_text` → teks ORIGINAL/TERNORMALISASI dari pengguna
#              yang relevan dengan akun (tanpa sinonim/ekspansi).
#          (b) `retrieval_hint` → ringkasan singkat (berbasis apa yang pengguna minta)
#              untuk membantu LLM pemilih akun.
#
# Prinsip penting:
# - JANGAN menghalusinasikan apa yang ingin dicari:
#   - Jangan menambah istilah akun atau sinonim yang tidak muncul di kueri (setelah koreksi typo).
#   - `retrieval_embedding_text` harus berupa kata/frasa dari kueri pengguna sendiri,
#     hanya boleh dirapikan ejaannya.
#
# Aturan penolakan:
# - Query di luar scope APBD → `feasible = false`.
# - Query terlalu ambigu → `feasible = false`.
# - Query terlalu sedikit konteks → `feasible = false`.
# - Jika `feasible = false`, wajib memberikan alasan di `reason_if_rejected`.
#
# Prasyarat:
#   pip install google-genai python-dotenv
#   dan set:
#     GOOGLE_API_KEY=...   (di .env atau environment)

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List

from region_resolver import RegionResolver

from dotenv import load_dotenv
from google import genai


def _load_rules_md() -> str:
    """
    Membaca dokumen aturan intent normalizer dari:
      ./external_knowledge/intent_normalizer_context.md
    """
    this_file = Path(__file__).resolve()
    project_root = this_file.parent  # ./backend → root
    rules_path = project_root / "external_knowledge" / "intent_normalizer_context.md"

    if not rules_path.exists():
        raise FileNotFoundError(
            f"Rules MD untuk intent normalizer tidak ditemukan: {rules_path}"
        )

    return rules_path.read_text(encoding="utf-8")


class IntentNormalizer:
    """
    Pembungkus pemanggilan Gemini untuk normalisasi intent.

    Output intent (dict) dijamin minimal memiliki:
    - query_original (str)
    - query_normalized (str)
    - feasible (bool)
    - reason_if_rejected (str; boleh kosong jika feasible = true)
    - retrieval_embedding_text (str; non-kosong, berisi frasa dari kueri)
    - retrieval_hint (str; non-kosong, ringkasan fokus akun)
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
        
        self.region_resolver = RegionResolver.from_default_csv()

    def _build_prompt(self, user_query: str) -> str:
        """
        Menyusun prompt gabungan:

        - rules_text: berisi:
          - scope sistem
          - kriteria penerimaan/penolakan
          - skema JSON intent
          - cara mengisi retrieval_* (tanpa sinonim/ekspansi)
        - blok khusus yang menandai kueri pengguna.
        """
        bridge = """
==============================
USER QUERY (KUERI PENGGUNA)
==============================

Di bawah ini adalah kueri asli dari pengguna. Gunakan dokumen aturan di atas
sebagai referensi. Bersihkan typo/ambiguitas seperlunya, tetapkan apakah
permintaan DIDUKUNG atau DITOLAK oleh prototipe, dan kembalikan SATU objek
JSON yang valid mengikuti skema intent yang sudah didefinisikan.

Ingat:
- RAG HANYA untuk mencari akun Pendapatan/Belanja/Pembiayaan (level 1/2/3)
  yang paling relevan dengan konsep yang diminta.
- `retrieval_embedding_text` hanya boleh memuat kata/frasa yang berasal dari
  kueri (setelah perbaikan typo). Jangan menambah sinonim baru.
- `retrieval_hint` boleh merangkum measure yang disebut pengguna, tetapi
  tetap berdasarkan kata/frasa dari kueri (tanpa mengarang akun baru).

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
- `retrieval_embedding_text` (teks untuk di-embed pada vector store akun,
  berisi kata/frasa dari kueri),
- `retrieval_hint` (ringkasan singkat fokus akun/konsep fiskal, masih
  berbasis kata/frasa kueri).

JSON:
"""
        return self.rules_text + bridge + user_query + tail

    def _extract_json(self, raw_text: str) -> Dict[str, Any]:
        """
        Ekstrak JSON dari teks balasan LLM.
        """
        text = raw_text.strip()

        # Hilangkan block markdown ``` jika ada
        if text.startswith("```"):
            text = re.sub(r"^```[a-zA-Z0-9_+-]*", "", text).strip()
            if text.endswith("```"):
                text = text[: -3].strip()

        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise ValueError(f"Tidak ditemukan JSON yang valid dalam respons LLM: {text!r}")

        json_str = text[start : end + 1]
        return json.loads(json_str)

    # ------------------------------------------------------------------
    # POST-PROCESSING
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

    def _is_too_vague(self, intent: Dict[str, Any]) -> bool:
        """
        Intent dianggap terlalu kabur jika:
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
        Jika LLM tidak mengisi retrieval_embedding_text / retrieval_hint:

        - retrieval_embedding_text:
          - gunakan frasa/istilah dari kueri pengguna (query_normalized),
            khususnya bagian yang terkait measures.
          - tidak boleh menambah sinonim/istilah baru.
        - retrieval_hint:
          - ringkasan measures yang disebut pengguna (berbasis name/hints),
            tetap menggunakan kata dari kueri.
        """
        qe = self._ensure_string(intent, "query_original", "")
        qn = self._ensure_string(intent, "query_normalized", qe or "")

        measures = intent.get("measures") or []

        # Kumpulkan name + account_hints sebagai kandidat frasa dari kueri
        # (diasumsikan LLM mengisinya dari kueri, bukan dari halusinasi).
        phrase_tokens: List[str] = []
        for m in measures:
            if not isinstance(m, dict):
                continue
            name = m.get("name")
            if isinstance(name, str) and name.strip():
                phrase_tokens.append(name.strip())
            hints = m.get("account_hints") or []
            for h in hints:
                if isinstance(h, str) and h.strip():
                    phrase_tokens.append(h.strip())

        # Jika tidak ada apa pun di measures, gunakan query_normalized sebagai fallback.
        if not phrase_tokens:
            phrase_tokens.append(qn)

        # Hilangkan duplikasi sambil mempertahankan urutan
        def uniq(seq: List[str]) -> List[str]:
            seen = set()
            out = []
            for s in seq:
                if s not in seen:
                    seen.add(s)
                    out.append(s)
            return out

        phrase_tokens = uniq([p for p in phrase_tokens if p])

        # retrieval_embedding_text
        emb_text = intent.get("retrieval_embedding_text")
        if not isinstance(emb_text, str) or not emb_text.strip():
            # Format pendek: frasa-frasa dipisah titik koma
            # Contoh: "belanja pegawai; belanja modal; pendapatan"
            emb_text = "; ".join(phrase_tokens) if phrase_tokens else (qn or qe or "")
            intent["retrieval_embedding_text"] = emb_text

        # retrieval_hint
        hint = intent.get("retrieval_hint")
        if not isinstance(hint, str) or not hint.strip():
            # Ringkasan: "measures: belanja pegawai, belanja modal, pendapatan"
            measure_names: List[str] = []
            for m in measures:
                if not isinstance(m, dict):
                    continue
                name = m.get("name")
                if isinstance(name, str) and name.strip():
                    measure_names.append(name.strip())
            measure_names = uniq(measure_names)

            if measure_names:
                hint = "measures: " + ", ".join(measure_names)
            else:
                hint = qn or qe or ""

            intent["retrieval_hint"] = hint

        # Hard guarantee terakhir
        if not intent.get("retrieval_embedding_text"):
            intent["retrieval_embedding_text"] = qn or qe or ""
        if not intent.get("retrieval_hint"):
            intent["retrieval_hint"] = qn or qe or ""

    def _postprocess_intent(self, intent: Dict[str, Any]) -> Dict[str, Any]:
        """
        Jaminan akhir:
        - feasible pasti bool
        - intent terlalu kabur → feasible=false + alasannya
        - retrieval_embedding_text / retrieval_hint selalu terisi
        """
        if not isinstance(intent, dict):
            raise ValueError(f"Respons LLM bukan JSON object: {intent!r}")

        self._ensure_string(intent, "query_original", "")
        self._ensure_string(intent, "query_normalized", intent["query_original"])

        feasible = intent.get("feasible")
        if not isinstance(feasible, bool):
            feasible = False
            intent["feasible"] = False

        reason = self._ensure_string(intent, "reason_if_rejected", "")

        # Tolak jika terlalu kabur walaupun LLM bilang feasible
        if feasible and self._is_too_vague(intent):
            feasible = False
            intent["feasible"] = False
            if not reason.strip():
                reason = (
                    "Query terlalu umum/ambigu dan tidak menyebut waktu, wilayah, "
                    "atau jenis nilai APBD yang jelas."
                )
            intent["reason_if_rejected"] = reason

        # Jika feasible=false dan alasan kosong → isi default
        if not feasible and not reason.strip():
            intent["reason_if_rejected"] = (
                "Query tidak dapat dipenuhi oleh prototipe (di luar ruang lingkup APBD, terlalu ambigu, "
                "atau terlalu sedikit konteks tentang tahun/wilayah/akun)."
            )

        # Bangun retrieval_* jika belum diisi atau kosong
        self._build_retrieval_fallbacks(intent)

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
        - Post-processing
        - Resolusi nama daerah (kab/kota) ke dim_region
        """
        prompt = self._build_prompt(user_query=user_query)

        resp = self.client.models.generate_content(
            model=self.model_name,
            contents=prompt,
        )

        raw_text = getattr(resp, "text", None)
        if not raw_text:
            # fallback defensif: coba ambil dari candidates kalau ada
            try:
                parts = []
                for p in resp.candidates[0].content.parts:
                    if hasattr(p, "text") and p.text:
                        parts.append(p.text)
                raw_text = "\n".join(parts).strip()
            except Exception as e:  # pragma: no cover
                raise RuntimeError(f"Tidak bisa mengekstrak teks dari respons Gemini: {e}")

        intent = self._extract_json(raw_text)
        intent = self._postprocess_intent(intent)

        # NEW: resolusi canonical untuk include_namapemda via dim_region.csv
        try:
            self.region_resolver.apply_to_intent(intent)
        except Exception as e:
            # Jangan matikan seluruh pipeline hanya karena resolver error.
            # Biarkan intent tetap jalan tapi tambahkan catatan.
            note = f"[region_resolver_error] {e}"
            prev = (intent.get("notes_for_sql_planner") or "").strip()
            intent["notes_for_sql_planner"] = (prev + "\n" + note).strip() if prev else note

        return intent

