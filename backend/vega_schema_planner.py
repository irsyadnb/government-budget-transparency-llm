#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# File: ./backend/vega_schema_planner.py
#
# Fungsi:
# - Mengambil hasil eksekusi SQL dan konteks dari tahap sebelumnya
# - Memanggil LLM (gemini-2.5-flash-lite) untuk menghasilkan spesifikasi Vega-Lite JSON
# - Mengikuti kebijakan visualisasi dari viz_policy.md
# - Menggunakan contoh-contoh Vega-Lite dari ./external_knowledge/vega_examples/ sebagai referensi
#
# Prinsip:
# - JANGAN menghalusinasikan data yang tidak ada
# - Gunakan field yang tersedia dari hasil SQL
# - Ikuti best practices Vega-Lite untuk visualisasi data fiskal
# - Pertimbangkan intent pengguna dan notes_for_visualizer dari SQL planner
# - PELAJARI struktur dari contoh-contoh yang diberikan untuk menghasilkan spec yang valid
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

from dotenv import load_dotenv
from google import genai


def _load_viz_policy_md() -> str:
    """
    Membaca dokumen kebijakan visualisasi dari:
      ./external_knowledge/viz_policy.md
    """
    this_file = Path(__file__).resolve()
    project_root = this_file.parent  # ./backend
    policy_path = project_root / "external_knowledge" / "viz_policy.md"

    if not policy_path.exists():
        raise FileNotFoundError(
            f"Viz policy MD tidak ditemukan: {policy_path}"
        )

    return policy_path.read_text(encoding="utf-8")


def _load_vega_examples() -> Dict[str, Any]:
    """
    Membaca semua contoh Vega-Lite dari:
      ./external_knowledge/vega_examples/
    
    Return:
      dict dengan key = nama file (tanpa .json), value = parsed JSON
    """
    this_file = Path(__file__).resolve()
    examples_dir = this_file.parent / "external_knowledge" / "vega_examples"
    
    if not examples_dir.exists():
        return {}
    
    examples = {}
    for json_file in examples_dir.glob("*.json"):
        try:
            with open(json_file, "r", encoding="utf-8") as f:
                examples[json_file.stem] = json.load(f)
        except Exception as e:
            # Skip file yang gagal di-load
            print(f"Warning: Gagal load {json_file.name}: {e}")
            continue
    
    return examples


class VegaSchemaPlanner:
    """
    Kelas pembungkus pemanggilan LLM untuk membuat spesifikasi Vega-Lite
    dari hasil SQL dan konteks pipeline.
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
        self.viz_policy = _load_viz_policy_md()
        self.vega_examples = _load_vega_examples()

    def _build_prompt(
        self,
        intent: Dict[str, Any],
        sql_plan: Dict[str, Any],
        execution_results: Dict[str, Dict[str, Any]],
    ) -> str:
        """
        Menyusun prompt untuk LLM dengan semua konteks yang diperlukan.
        
        Parameter:
        - intent: dict dari IntentNormalizer
        - sql_plan: dict dari SQLPlanner (sql_queries, comments, notes_for_visualizer)
        - execution_results: dict dari sql_executor.execute()
          Format: {"0": {raw_sql, validated_sql, rows, cols, row_count, error}, ...}
        """
        intent_json = json.dumps(intent, ensure_ascii=False, indent=2)
        sql_plan_json = json.dumps(sql_plan, ensure_ascii=False, indent=2)
        
        # Format execution results untuk LLM (ambil rows + cols, skip error details)
        formatted_results = []
        for idx, result in execution_results.items():
            if result.get("error"):
                formatted_results.append({
                    "query_index": idx,
                    "error": result["error"],
                    "status": "failed"
                })
            else:
                rows = result.get("rows", [])
                cols = result.get("cols", [])
                # Batasi sampel rows untuk menghindari token overflow
                sample_rows = rows[:10] if rows else []
                formatted_results.append({
                    "query_index": idx,
                    "columns": cols,
                    "row_count": len(rows),
                    "sample_rows": sample_rows,
                    "status": "success"
                })
        
        results_json = json.dumps(formatted_results, ensure_ascii=False, indent=2)
        
        # Format Vega examples untuk LLM
        examples_text = ""
        if self.vega_examples:
            examples_text = "\n\n==============================\nVEGA-LITE EXAMPLES (REFERENSI)\n==============================\n\n"
            examples_text += "Berikut adalah contoh-contoh Vega-Lite schema yang VALID dan TERUJI.\n"
            examples_text += "Gunakan ini sebagai REFERENSI untuk struktur, encoding, dan format yang benar.\n\n"
            
            for name, spec in self.vega_examples.items():
                examples_text += f"--- {name.upper().replace('_', ' ')} ---\n"
                examples_text += json.dumps(spec, ensure_ascii=False, indent=2)
                examples_text += "\n\n"

        instructions = f"""
Anda adalah asisten teknis yang bertugas untuk MEMBUAT SPESIFIKASI VEGA-LITE untuk visualisasi data APBD. 
Anda bekerja di akhir pipeline:

  natural language → intent → RAG akun → pemilihan akun → SQL planning → SQL execution → VEGA SCHEMA PLANNER

Data yang Anda miliki:
1) INTENT JSON: permintaan asli dari pengguna yang sudah dinormalisasi
2) SQL PLAN: rencana SQL yang sudah dibuat, termasuk notes_for_visualizer
3) EXECUTION RESULTS: hasil eksekusi kueri SQL (data aktual dengan kolom dan baris)
4) VEGA-LITE EXAMPLES: contoh-contoh schema yang valid sebagai referensi

TUGAS ANDA:
- BACA intent pengguna untuk memahami apa yang ingin divisualisasikan
- BACA notes_for_visualizer dari SQL planner untuk panduan teknis
- ANALISIS struktur dan isi data dari execution results
- BUAT spesifikasi Vega-Lite yang sesuai dengan:
  * Intent pengguna (tren, perbandingan, komposisi, dll)
  * Jenis dan struktur data aktual
  * Best practices visualisasi data fiskal
  * Kebijakan visualisasi yang diberikan

BATASAN PENTING:
- JANGAN membuat field yang tidak ada di execution results
- JANGAN mengasumsikan struktur data di luar yang diberikan
- Gunakan HANYA kolom yang tersedia dari execution results
- Pastikan spesifikasi Vega-Lite valid (sesuai schema Vega-Lite v5)
- Pilih tipe chart yang paling sesuai dengan data dan intent:
  * Line chart: untuk tren waktu/temporal (has_year_range)
  * Bar chart: untuk perbandingan kategori (compare_regions, compare_accounts)
  * Grouped bar: untuk perbandingan multi-dimensi (anggaran vs realisasi)
  * Stacked bar: untuk komposisi (proporsi/porsi dari total)
  * Heatmap: untuk matriks data (many_categories × many_years)
- Pertimbangkan jumlah data:
  * Jika terlalu banyak baris (>20), gunakan top-N atau aggregation
  * Untuk bar chart horizontal, limit 10-15 items
- Gunakan format yang user-friendly:
  * Label axis yang jelas dalam Bahasa Indonesia
  * Tooltip yang informatif
  * Format angka Rupiah dengan "s" (short) atau ",.0f"
  * Title yang menjelaskan visualisasi

KEBIJAKAN VISUALISASI:
{self.viz_policy}
{examples_text}
PENTING: Contoh-contoh di atas menggunakan Vega-Lite v6, tetapi Anda HARUS menggunakan v5.
Perbedaan utama:
- v6 menggunakan "xOffset" untuk grouped bar → v5 gunakan "column" encoding atau layer
- Struktur dasar sama: $schema, data, mark, encoding
- Gunakan referensi contoh untuk pattern encoding yang benar

SKEMA JSON OUTPUT YANG DIINGINKAN (SATU OBJEK SAJA):

{{
  "vega_spec": {{
    "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
    "description": string,
    "data": {{"values": [...]}},
    "mark": string | object,
    "encoding": {{...}},
    "title": string,
    "width": number | "container",
    "height": number | "container",
    ... (properti Vega-Lite lainnya seperti config, transform, dll)
  }},
  "narrative": string,  // JELASKAN apa yang ditampilkan visualisasi (1-3 kalimat)
  "insights": [string]  // BERIKAN 2-3 insight atau observasi dari data (sangat direkomendasikan)
}}

ATURAN TAMBAHAN:
- vega_spec harus valid sesuai Vega-Lite v5 schema
- PELAJARI dan TIRU struktur dari contoh-contoh yang diberikan:
  * LINE CHART: gunakan untuk tren temporal, mark="line", x temporal/ordinal, y quantitative
  * BAR CHART: gunakan untuk perbandingan kategori, mark="bar", x nominal, y quantitative
  * GROUPED BAR: gunakan facet atau layer untuk mengelompokkan (bukan xOffset)
  * STACKED BAR: gunakan color encoding + aggregate, LLM akan otomatis stack
- data.values harus diisi dengan data dari execution results
  * Transformasi format jika perlu (misalnya tuple → object dengan key sesuai cols)
  * Jika ada multiple queries, pilih yang paling relevan atau gabungkan dengan bijak
- Gunakan encoding yang sesuai (x, y, color, size, tooltip, dll)
  * WAJIB: lihat contoh untuk pattern encoding yang benar
  * Untuk temporal: type="temporal" (date) atau type="ordinal" (year sebagai kategori)
  * Untuk kategori: type="nominal" atau type="ordinal"
  * Untuk numerik: type="quantitative"
- Sertakan format untuk angka besar:
  * "format": "s" untuk notasi short (1M, 1B, 1T)
  * "format": ",.0f" untuk format dengan koma pemisah ribuan
  * "format": ".2s" untuk 2 digit signifikan
- Untuk Rupiah, tambahkan:
  * axis.title: "... (Rp)" atau "... (dalam Miliar Rupiah)"
  * tooltip dengan format yang jelas dan prefix "Rp "
- Tambahkan tooltip yang informatif (semua dimensi + metric)
  * SELALU sertakan semua field penting di tooltip
  * Format tooltip sesuai tipe data (nominal/quantitative)
- Gunakan color scheme yang profesional:
  * "category10" untuk kategori umum
  * "blues" atau "greens" untuk sequential
  * "redyellowgreen" untuk diverging
  * Bisa define custom colors via scale.range jika perlu (lihat contoh stacked bar)
- Title harus deskriptif dan jelas (lihat contoh)
- Narrative harus menjelaskan visualisasi secara ringkas dan jelas
- Insights sebaiknya berisi observasi menarik dari data:
  * Trend (naik/turun)
  * Anomali (spike/drop signifikan)
  * Perbandingan (wilayah tertinggi/terendah)
  * Pattern (seasonal, cyclic)

FORMAT KELUARAN:
- Kembalikan HANYA SATU objek JSON.
- TANPA penjelasan di luar JSON.
- TANPA blok markdown (```).

==============================
INTENT JSON
==============================
{intent_json}

==============================
SQL PLAN
==============================
{sql_plan_json}

==============================
EXECUTION RESULTS
==============================
{results_json}

==============================
OUTPUT JSON
==============================

Hanya tulis satu objek JSON sesuai skema di atas:
"""
        return instructions

    @staticmethod
    def _extract_json(raw_text: str) -> Dict[str, Any]:
        """
        Ekstrak JSON dari respons LLM.
        """
        text = raw_text.strip()

        # Hilangkan block markdown jika ada
        if text.startswith("```"):
            text = re.sub(r"^```[a-zA-Z0-9_+-]*", "", text).strip()
            if text.endswith("```"):
                text = text[: -3].strip()

        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise ValueError(f"Tidak ditemukan JSON valid dalam respons LLM: {text!r}")

        json_str = text[start : end + 1]
        
        data = json.loads(json_str)

        # Validasi struktur dasar
        if "vega_spec" not in data:
            raise ValueError("Field 'vega_spec' tidak ditemukan dalam respons LLM.")
        
        vega_spec = data["vega_spec"]
        if not isinstance(vega_spec, dict):
            raise ValueError("Field 'vega_spec' harus berupa object JSON.")

        # Pastikan vega_spec memiliki komponen dasar
        required_fields = ["data", "mark"]
        for field in required_fields:
            if field not in vega_spec:
                raise ValueError(f"Field '{field}' wajib ada dalam vega_spec.")

        # Validasi narrative
        narrative = data.get("narrative")
        if not isinstance(narrative, str):
            data["narrative"] = ""

        # Validasi insights
        insights = data.get("insights")
        if not isinstance(insights, list):
            data["insights"] = []

        return data

    def create_vega_schema(
        self,
        intent: Dict[str, Any],
        sql_plan: Dict[str, Any],
        execution_results: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Membuat spesifikasi Vega-Lite dari hasil SQL.

        Parameter:
        - intent: dict, output dari IntentNormalizer
        - sql_plan: dict, output dari SQLPlanner (sql_queries, comments, notes_for_visualizer)
        - execution_results: dict, output dari sql_executor.execute()
          Format: {"0": {raw_sql, validated_sql, rows, cols, row_count, error}, ...}

        Return:
        - dict dengan struktur:
          {
            "vega_spec": {...},  # Spesifikasi Vega-Lite lengkap
            "narrative": str,    # Narasi singkat tentang visualisasi
            "insights": [str]    # Insight dari data
          }
        """
        # Validasi input
        if not execution_results:
            raise ValueError("execution_results tidak boleh kosong.")
        
        # Cek apakah ada hasil yang berhasil
        has_success = any(
            not result.get("error") and result.get("row_count", 0) > 0
            for result in execution_results.values()
        )
        
        if not has_success:
            raise ValueError(
                "Tidak ada query yang berhasil menghasilkan data. "
                "Tidak bisa membuat visualisasi dari data kosong."
            )

        prompt = self._build_prompt(
            intent=intent,
            sql_plan=sql_plan,
            execution_results=execution_results,
        )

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

        vega_schema = self._extract_json(raw_text)
        return vega_schema
