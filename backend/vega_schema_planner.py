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
        previous_errors: List[Dict[str, Any]] = None
    ) -> str:
        """
        Menyusun prompt untuk LLM dengan semua konteks yang diperlukan.
        
        Parameter:
        - intent: dict dari IntentNormalizer
        - sql_plan: dict dari SQLPlanner (sql_queries, comments, notes_for_visualizer)
        - execution_results: dict dari sql_executor.execute()
          Format: {"0": {raw_sql, validated_sql, rows, cols, row_count, error}, ...}
        - previous_errors: List[dict], error dari attempt sebelumnya untuk retry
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
                
                # Analisis data untuk memberikan konteks yang lebih baik
                data_summary = {
                    "query_index": idx,
                    "columns": cols,
                    "row_count": len(rows),
                    "status": "success"
                }
                
                # Jika data terlalu besar untuk disertakan semua, berikan sample + statistik
                if len(rows) > 50:
                    # Batasi sampel rows untuk menghindari token overflow
                    sample_rows = rows[:20] if rows else []
                    data_summary["sample_rows"] = sample_rows
                    data_summary["note"] = f"Showing first 20 of {len(rows)} rows. YOU MUST USE ALL {len(rows)} ROWS IN YOUR VEGA SPEC."
                    
                    # Berikan informasi tentang unique values untuk kolom kategorikal
                    if rows and isinstance(rows[0], (list, tuple)):
                        # Data dalam format tuple/list, perlu mapping ke cols
                        unique_values = {}
                        for col_idx, col_name in enumerate(cols):
                            try:
                                unique_vals = list(set(row[col_idx] for row in rows if row[col_idx] is not None))
                                if len(unique_vals) <= 20:  # Hanya untuk kolom dengan nilai unique terbatas
                                    unique_values[col_name] = unique_vals
                            except:
                                pass
                        if unique_values:
                            data_summary["unique_values"] = unique_values
                    elif rows and isinstance(rows[0], dict):
                        # Data sudah dalam format dict
                        unique_values = {}
                        for col_name in cols:
                            try:
                                unique_vals = list(set(row.get(col_name) for row in rows if row.get(col_name) is not None))
                                if len(unique_vals) <= 20:
                                    unique_values[col_name] = unique_vals
                            except:
                                pass
                        if unique_values:
                            data_summary["unique_values"] = unique_values
                else:
                    # Jika data tidak terlalu besar, sertakan semua
                    data_summary["all_rows"] = rows
                    data_summary["note"] = f"All {len(rows)} rows are provided. USE ALL OF THEM in your vega spec."
                
                formatted_results.append(data_summary)
        
        results_json = json.dumps(formatted_results, ensure_ascii=False, indent=2)
        
        # Format error feedback dari attempt sebelumnya
        error_feedback = ""
        if previous_errors:
            # Get available fields from execution results
            available_fields = self._get_available_fields(execution_results)
            
            error_feedback = "\n\n==============================\n⚠️ PREVIOUS VALIDATION ERRORS (LEARN FROM THESE!)\n==============================\n\n"
            error_feedback += f"You made {len(previous_errors)} previous attempt(s) that FAILED validation.\n"
            error_feedback += f"AVAILABLE FIELDS IN DATA: {available_fields}\n"
            error_feedback += "Here are the errors you MUST FIX in this attempt:\n\n"
            
            for err in previous_errors:
                error_feedback += f"--- Attempt {err['attempt']} Error ---\n"
                error_feedback += f"Error: {err['error']}\n"
                
                # Extract field name from error if it's a field not found error
                if "tidak ditemukan dalam data" in err['error'] or "not found in data" in err['error'].lower():
                    # Try to extract the problematic field name
                    field_match = re.search(r"Field '([^']+)'", err['error'])
                    if field_match:
                        bad_field = field_match.group(1)
                        error_feedback += f"❌ PROBLEMATIC FIELD: '{bad_field}' - THIS FIELD DOES NOT EXIST!\n"
                        error_feedback += f"✅ USE ONLY THESE FIELDS: {available_fields}\n"
                
                error_feedback += "\n"
            
            error_feedback += "CRITICAL INSTRUCTIONS FOR RETRY:\n"
            error_feedback += "1. READ the error message carefully - it tells you exactly what's wrong\n"
            error_feedback += f"2. ONLY USE THESE FIELDS: {available_fields}\n"
            error_feedback += "3. DO NOT invent field names like 'total_value_billions' if not in the list above\n"
            error_feedback += "4. If you need to transform data (e.g., convert to billions), use 'calculate' transform:\n"
            error_feedback += "   \"transform\": [{\"calculate\": \"datum.value_idr / 1000000000\", \"as\": \"value_billions\"}]\n"
            error_feedback += "5. If you need to aggregate, use 'aggregate' transform in Vega-Lite\n"
            error_feedback += "6. Field names are CASE-SENSITIVE - match them EXACTLY\n"
            error_feedback += "7. After transform, you can use the new field in encoding\n\n"
        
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

{error_feedback}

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
  * Jika data memiliki banyak kategori/dimensi, pastikan SEMUA kategori ditampilkan
  * Untuk agregasi, gunakan transform di Vega-Lite, JANGAN filter di data.values
  * Jika perlu limit (top-N), gunakan transform dengan window atau aggregate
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

CRITICAL - DATA HANDLING:
- Untuk data.values: Anda dapat memberikan PLACEHOLDER atau SAMPLE DATA REPRESENTATIVE saja
- Sistem akan OTOMATIS mengganti data.values dengan SEMUA data dari execution results setelah Anda selesai
- FOKUS Anda adalah membuat encoding, mark, dan struktur visualisasi yang BENAR
- PASTIKAN encoding Anda sesuai dengan SEMUA kolom dan nilai yang ada di execution results
- Jika execution results menunjukkan "unique_values" untuk kolom tertentu (misal provinsi: [Jawa Barat, Jawa Tengah, Jawa Timur]),
  pastikan encoding Anda dapat menampilkan SEMUA nilai tersebut
- Jika execution results menunjukkan row_count yang besar (misal 4143 rows), jangan khawatir tentang ukuran data.values -
  cukup buat struktur yang benar dengan sample data, sistem akan inject full data
- CONTOH: Untuk perbandingan 3 provinsi, cukup buat sample dengan 1-2 row per provinsi per kategori,
  tapi pastikan encoding (x, y, color, dll) dapat handle semua provinsi
- Transformasi format: pastikan data.values berupa array of objects dengan key sesuai cols
- Jika ada multiple queries, pilih yang paling relevan atau gabungkan dengan bijak

⚠️ CRITICAL - FIELD NAMES MUST MATCH EXACTLY:
- LIHAT kolom yang tersedia di execution results "columns" array
- HANYA gunakan field names yang ADA di "columns"
- Field names CASE-SENSITIVE - "value_idr" ≠ "Value_IDR" ≠ "value_billions"
- JANGAN buat field seperti "total_value_billions" jika tidak ada di columns
- Jika perlu aggregasi/transformasi, gunakan Vega-Lite "transform" dengan "calculate" atau "aggregate"
- CONTOH BENAR: columns=["tahun","jenis","provinsi","value_idr"] → encoding hanya boleh pakai field ini
- CONTOH SALAH: encoding pakai "total_value_billions" padahal tidak ada di columns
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

    def _get_available_fields(self, execution_results: Dict[str, Dict[str, Any]]) -> List[str]:
        """
        Ekstrak daftar field yang tersedia dari execution results.
        
        Parameter:
        - execution_results: dict dari sql_executor.execute()
        
        Return:
        - list of field names yang tersedia
        """
        for result in execution_results.values():
            if not result.get("error") and result.get("cols"):
                return result["cols"]
        return []

    def _inject_full_data(
        self,
        vega_schema: Dict[str, Any],
        execution_results: Dict[str, Dict[str, Any]]
    ) -> Dict[str, Any]:
        """
        Inject full data from execution_results into vega_spec.data.values.
        
        This ensures that even if LLM only saw sample data, the final vega_spec
        contains ALL the data from the query results.
        
        Parameter:
        - vega_schema: dict dari _extract_json (output LLM)
        - execution_results: dict dengan format {"0": {rows, cols, ...}, ...}
        
        Return:
        - vega_schema dengan data.values yang sudah diisi lengkap
        """
        vega_spec = vega_schema.get("vega_spec", {})
        
        if "data" not in vega_spec or "values" not in vega_spec["data"]:
            # Jika LLM tidak membuat data.values, kita buat dari scratch
            vega_spec["data"] = {"values": []}
        
        # Ambil hasil query pertama yang berhasil
        successful_result = None
        for idx, result in execution_results.items():
            if not result.get("error") and result.get("row_count", 0) > 0:
                successful_result = result
                break
        
        if not successful_result:
            return vega_schema  # Tidak ada data untuk di-inject
        
        rows = successful_result.get("rows", [])
        cols = successful_result.get("cols", [])
        
        if not rows or not cols:
            return vega_schema
        
        # Convert rows ke format yang sesuai untuk Vega-Lite (array of objects)
        full_data = []
        for row in rows:
            if isinstance(row, dict):
                # Sudah dalam format dict
                full_data.append(row)
            elif isinstance(row, (list, tuple)):
                # Convert dari tuple/list ke dict
                row_dict = {}
                for i, col_name in enumerate(cols):
                    if i < len(row):
                        row_dict[col_name] = row[i]
                full_data.append(row_dict)
        
        # Inject full data ke vega_spec
        vega_spec["data"]["values"] = full_data
        vega_schema["vega_spec"] = vega_spec
        
        return vega_schema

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
        max_retries: int = 3
    ) -> Dict[str, Any]:
        """
        Membuat spesifikasi Vega-Lite dari hasil SQL dengan retry mechanism.

        Parameter:
        - intent: dict, output dari IntentNormalizer
        - sql_plan: dict, output dari SQLPlanner (sql_queries, comments, notes_for_visualizer)
        - execution_results: dict, output dari sql_executor.execute()
          Format: {"0": {raw_sql, validated_sql, rows, cols, row_count, error}, ...}
        - max_retries: int, maksimal percobaan retry jika validasi gagal (default: 3)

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

        # Import VegaSchemaExecutor untuk validasi
        from vega_schema_executor import VegaSchemaExecutor
        executor = VegaSchemaExecutor()
        
        last_error = None
        validation_errors = []
        
        for attempt in range(max_retries):
            try:
                print(f"\n--- Vega Schema Generation Attempt {attempt + 1}/{max_retries} ---")
                
                # Build prompt dengan feedback dari error sebelumnya
                prompt = self._build_prompt(
                    intent=intent,
                    sql_plan=sql_plan,
                    execution_results=execution_results,
                    previous_errors=validation_errors if attempt > 0 else None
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
                
                # Post-process: Inject full data from execution_results into vega_spec
                vega_schema = self._inject_full_data(vega_schema, execution_results)
                
                # Validate schema sebelum return
                try:
                    executor.validate_and_prepare(vega_schema)
                    print(f"✅ Vega schema validation SUCCESS on attempt {attempt + 1}")
                    return vega_schema
                except Exception as validation_error:
                    error_msg = str(validation_error)
                    print(f"❌ Validation failed on attempt {attempt + 1}: {error_msg}")
                    validation_errors.append({
                        "attempt": attempt + 1,
                        "error": error_msg,
                        "vega_spec": vega_schema.get("vega_spec", {})
                    })
                    last_error = validation_error
                    
                    # Jika ini bukan attempt terakhir, lanjut ke retry
                    if attempt < max_retries - 1:
                        continue
                    else:
                        # Attempt terakhir gagal, raise error
                        raise validation_error
                        
            except Exception as e:
                last_error = e
                if attempt == max_retries - 1:
                    # Attempt terakhir, raise error
                    raise RuntimeError(
                        f"Failed to generate valid Vega schema after {max_retries} attempts. "
                        f"Last error: {str(e)}"
                    )
                # Lanjut ke attempt berikutnya
                continue
        
        # Fallback jika loop selesai tanpa return (shouldn't happen)
        if last_error:
            raise last_error
        raise RuntimeError("Failed to generate Vega schema (unknown error)")
