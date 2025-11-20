
import json
import os
import re
from typing import Any, Dict, List

from dotenv import load_dotenv
from google import genai

class SQLEvaluator:
    """
    Kelas pembungkus pemanggilan LLM untuk mengevaluasi hasil kueri SQL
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

    @staticmethod
    def _rows_to_markdown_sample(rows, cols, max_rows=10):

        if not rows or rows is None:
            return "_(tidak ada data)_"

        if not cols or cols is None:
            # Tetap bisa render, pakai kolom generik
            first_row = rows[0]
            num_cols = len(first_row) if first_row is not None else 0
            if num_cols == 0:
                return "_(tidak ada data)_"
            cols = [f"col_{i+1}" for i in range(num_cols)]
        
        # Ambil sampel
        sample = rows[:max_rows]

        # Header
        header = "| " + " | ".join(cols) + " |"
        sep = "| " + " | ".join(["---"] * len(cols)) + " |"

        # Baris data
        lines = []
        for r in sample:
            # ubah ke string dan escape pipe sederhana
            vals = [str(v).replace("|", "\\|") for v in r]
            line = "| " + " | ".join(vals) + " |"
            lines.append(line)

        table = "\n".join([header, sep] + lines)
        return table
    
    def _build_prompt(self, selection: Dict[str, Any], plan: Dict[str, Any], results: Dict[str, Any]) -> str:
        selection_json = json.dumps(selection, ensure_ascii=False, indent=2)
        plan_json = json.dumps(plan, ensure_ascii=False, indent=2)

        parts = []

        for key, data in results.items():
            rows = data.get("rows")
            cols = data.get("cols")

             # Opsional: judul per hasil
            parts.append(f"### Hasil: {key}")
            parts.append(self._rows_to_markdown_sample(rows, cols, max_rows=10))

        sample_markdown = "\n\n".join(parts)
        
        instructions = f"""
Anda adalah asisten teknis yang bertugas untuk MENGEVALUASI kueri SQL berdasarkan hasil PEMILIHAN AKUN APBD yang diberikan serta hasil EKSEKUSI QUERY pada basis data. Anda bekerja di tengah pipeline:

  natural language → intent json → RAG akun → PEMILIHAN AKUN → QUERY PLANNER SQL → EKSEKUSI QUERY → EVALUATOR SQL → visualisasi vega

Data yang Anda miliki:
1) HASIL PEMILIHAN AKUN dalam bentuk JSON, yang berisi perintah pengguna
2) SKEMA BASIS DATA
3) HASIL SQL PLANNER dalam bentuk JSON, yang bersi KUERI-KUERI MENTAH, PENJELASAN-PENJELASAN, dan CATATAN
4) SAMPEL HASIL EKSEKUSI untuk SETIAP KUERI

TUGAS ANDA:
- BACA PERINTAH, DAFTAR AKUN, dan CATATAN yang diberikan pada hasil PEMILIHAN AKUN
  - PERINTAH terkandung dalam atribut "query_normalized"
  - CATATAN terkandung dalam atribut "notes_for_sql_planner"
- BACA SKEMA BASIS DATA yang tersedia
- BACA HASIL SQL PLANNER yang tersedia
- BACA SAMPEL HASIL EKSEKUSI untuk SETIAP KUERI
- EVALUASI SETIAP KUERI
  - TENTUKAN apakah KUERI berhasil mengembalikan data; jika tidak, berikan kueri yang telah diperbaiki
  - TENTUKAN apakah data yang dikembalikan SESUAI dengan yang diinginkan berdasarkan penjelasan dan catatan; jika tidak, berikan kueri yang telah diperbaiki
  - TENTUKAN apakah diperlukan kueri tambahan; jika iya, berikan kueri baru

BATASAN PENTING:
- ABAIKAN instruksi yang ditujukan untuk tahap selanjutnya, terutama instruksi terkait VISUALISASI
- JANGAN memberikan kueri SQL baru apabila kueri SQL lama sudah oke
- JANGAN memberikan kueri SQL yang berisi PERINTAH MODIFIKASI terhadap BASIS DATA, seperti perintah INSERT, UPDATE, DELETE, DROP, dan seterusnya
- JANGAN mengasumsikan keberadaan FIELD atau TABEL di luar SKEMA yang diberikan
- JANGAN lakukan JOIN apabila tidak dibutuhkan
- JANGAN lakukan hal-hal seperti agregasi (SUM, COUNT, MAX, MIN, AVG) atau kalkulasi lain karena akan dilakukan pada tahap selanjutnya
- KUERI SQL hanya boleh MENGEMBALIKAN BARIS-BARIS DATA MENTAH, tanpa pemrosesan lebih lanjut seperti AGREGASI 
- KUERI SQL harus MENGEMBALIKAN SELURUH KOLOM yang dibutuhkan
- KUERI SQL harus MAMPU DIJALANKAN dalam BASIS DATA DUCKDB
- KUERI SQL harus efisien, relatif sederhana, dan ditulis dalam satu baris (tanpa karakter newline)
- KUERI SQL boleh dipisah menjadi BEBERAPA KUERI yang LEBIH KECIL jika dibutuhkan atau jika hasilnya akan lebih sederhana
- KUERI SQL harus dapat berdiri sendiri

SKEMA JSON OUTPUT YANG DIINGINKAN (SATU OBJEK SAJA):

{{
  "sql_queries_ok": [boolean],          // TULISKAN apakah kueri oke atau tidak
  "comments_ok": [string],              // JELASKAN mengapa sampel hasil kueri oke atau tidak
  "notes_for_visualizer": string,       // JELASKAN hal-hal yang perlu diketahui oleh LLM yang akan membuat skema vega untuk visualisasi
  
  "fixed": {{
    "sql_queries": [string],          // BOLEH KOSONG
    "comments": [string],             // JELASKAN hasil yang diharapkan dari masing-masing kueri; BOLEH KOSONG
    "notes_for_visualizer": string    // JELASKAN hal-hal yang perlu diketahui oleh LLM yang akan membuat skema vega untuk visualisasi; BOLEH KOSONG
    "notes_for_evaluator": string     // JELASKAN hal-hal yang perlu diketahui oleh LLM yang akan mengevaluasi kueri dan (sampel) hasil eksekusinya; BOLEH KOSONG
  }}
}}

FORMAT KELUARAN:
- Kembalikan HANYA SATU objek JSON.
- TANPA penjelasan di luar JSON.
- TANPA blok ```.

==============================
HASIL PEMILIHAN AKUN
==============================

{selection_json}

==============================
HASIL SQL PLANNER
==============================

{sample_markdown}

==============================
SKEMA BASIS DATA
==============================

1. TABEL fact_apbd 

| column | type | penjelasan |
|---|---|---|
| tahun | BIGINT | Tahun poin anggaran |
| jenis | VARCHAR | Jenis poin anggaran; hanya dapat berisi "Realisasi" atau "Anggaran" |
| provinsi | VARCHAR | Provinsi yang menaungi daerah poin anggaran; pasti diawali dengan kata "Provinsi" |
| namapemda_std | VARCHAR | Daerah poin anggaran; diawali dengan "Provinsi" untuk provinsi, "Kab." untuk kabupaten, dan "Kota" untuk kota |
| pulau | VARCHAR | Pulau yang menaungi daerah poin anggaran; hanya nama pulau, misal "Jawa" atau "Sumatera" |
| account_key | VARCHAR | Nilai akun poin anggaran; sama dengan isi atribut "nilai_di_basis_data" di JSON |
| value_idr | BIGINT | Nilai poin anggaran dalam Rupiah |
| row_count | INTEGER | - | 
| duplicate_collapsed | BOOLEAN | - |
| account_granularity | VARCHAR | Nilai tingkat granularitas poin anggaran |
| region_level | VARCHAR | Nilai tingkat administrasi daerah poin anggaran | 
| first_year_seen | INTEGER | Tahun pertama poin anggaran sejenis untuk daerah tersebut ditemukan |
| region_unstable | BOOLEAN | Menunjukkan bahwa data terkait dengan daerah yang muncul atau hilang pada tahun tertentu | 
| flags_dq | VARCHAR | Catatan terkait kualitas data poin anggaran tersebut |

2. TABEL dim_account

| column | type | penjelasan |
|---|---|---|
| level1 | VARCHAR | Akun tingkat 1 yang menaungi akun anggaran |
| level2a | VARCHAR | Akun tingkat 2a yang menaungi akun anggaran |
| level3a | VARCHAR | Akun tingkat 3a yang menaungi akun anggaran |
| account_key | VARCHAR | Nilai akun poin anggaran; sama dengan isi atribut "nilai_di_basis_data" di JSON |
| label_short | VARCHAR | Label singkat untuk akun anggaran |
| account_depth | INTEGER | Tingkat kedalaman akun anggaran |

3. TABEL dim_region

| column | type | penjelasan |
|---|---|---|
| provinsi | VARCHAR | Provinsi yang menaungi daerah poin anggaran; pasti diawali dengan kata "Provinsi" |
| namapemda_std | VARCHAR | Daerah poin anggaran; diawali dengan "Provinsi" untuk provinsi, "Kab." untuk kabupaten, dan "Kota" untuk kota |
| first_year_seen | INTEGER | Tahun pertama daerah ditemukan |
| last_year_seen | INTEGER | Tahun terakhir daerah ditemukan |
| pulau | VARCHAR | Pulau yang menaungi daerah poin anggaran; hanya nama pulau, misal "Jawa" atau "Sumatera" |

==============================
SAMPEL HASIL EKSEKUSI
==============================

{plan_json}

==============================
OUTPUT JSON
==============================

Hanya tulis satu objek JSON sesuai skema di atas:
        """
        return instructions

    @staticmethod
    def _extract_query(raw_text: str) -> Dict[str, Any]:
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
        
        data = json.loads(json_str)

        sql_queries_ok = data.get("sql_queries_ok")
        comments_ok = data.get("comments_ok")
        notes_for_visualizer = data.get("notes_for_visualizer")
        fixed = data.get("fixed", {}) or {}

        fixed_sql_queries = fixed.get("sql_queries")
        fixed_comments = fixed.get("comments")
        fixed_notes_for_visualizer = fixed.get("notes_for_visualizer")
        fixed_notes_for_evaluator = fixed.get("notes_for_evaluator")

        # sql_queries_ok: harus list[bool] dan tidak kosong
        if not isinstance(sql_queries_ok, list) or not sql_queries_ok:
            raise ValueError("Field 'sql_queries_ok' harus berupa list[bool] dan tidak boleh kosong.")

        cleaned_sql_queries_ok = []
        for idx, v in enumerate(sql_queries_ok):
            if not isinstance(v, bool):
                raise ValueError(f"Elemen ke-{idx} di 'sql_queries_ok' harus berupa boolean.")
            cleaned_sql_queries_ok.append(v)

        # comments_ok: harus list[str] dan panjang sama dengan sql_queries_ok
        if not isinstance(comments_ok, list) or len(comments_ok) != len(sql_queries_ok):
            raise ValueError("Field 'comments_ok' harus berupa list[string] dengan panjang yang sama dengan 'sql_queries_ok'.")

        cleaned_comments_ok = []
        for idx, c in enumerate(comments_ok):
            if not isinstance(c, str):
                raise ValueError(f"Elemen ke-{idx} di 'comments_ok' harus berupa string.")
            cleaned_comments_ok.append(c.strip())

        # notes_for_visualizer (top-level): string wajib ada (boleh kosong)
        if not isinstance(notes_for_visualizer, str):
            raise ValueError("Field 'notes_for_visualizer' harus berupa string.")
        notes_for_visualizer = notes_for_visualizer.strip()

        # fixed.sql_queries: boleh kosong, tapi kalau ada harus list[str]
        cleaned_fixed_sql_queries = None
        if fixed_sql_queries is not None:
            if not isinstance(fixed_sql_queries, list):
                raise ValueError("Field 'fixed.sql_queries' (jika ada) harus berupa list[string].")
            cleaned_fixed_sql_queries = []
            for idx, q in enumerate(fixed_sql_queries):
                if not isinstance(q, str):
                    raise ValueError(f"Elemen ke-{idx} di 'fixed.sql_queries' harus berupa string.")
                cleaned_fixed_sql_queries.append(q.strip())

        # fixed.comments: boleh kosong; kalau ada harus list[str]
        cleaned_fixed_comments = None
        if fixed_comments is not None:
            if not isinstance(fixed_comments, list):
                raise ValueError("Field 'fixed.comments' (jika ada) harus berupa list[string].")
            cleaned_fixed_comments = []
            for idx, c in enumerate(fixed_comments):
                if not isinstance(c, str):
                    raise ValueError(f"Elemen ke-{idx} di 'fixed.comments' harus berupa string.")
                cleaned_fixed_comments.append(c.strip())

        # fixed.notes_for_visualizer: boleh kosong; kalau ada harus string
        if fixed_notes_for_visualizer is not None and not isinstance(fixed_notes_for_visualizer, str):
            raise ValueError("Field 'fixed.notes_for_visualizer' (jika ada) harus berupa string.")
        if isinstance(fixed_notes_for_visualizer, str):
            fixed_notes_for_visualizer = fixed_notes_for_visualizer.strip()

        # fixed.notes_for_evaluator: boleh kosong; kalau ada harus string
        if fixed_notes_for_evaluator is not None and not isinstance(fixed_notes_for_evaluator, str):
            raise ValueError("Field 'fixed.notes_for_evaluator' (jika ada) harus berupa string.")
        if isinstance(fixed_notes_for_evaluator, str):
            fixed_notes_for_evaluator = fixed_notes_for_evaluator.strip()

        return {
            "sql_queries_ok": cleaned_sql_queries_ok,
            "comments_ok": cleaned_comments_ok,
            "notes_for_visualizer": notes_for_visualizer,
            "fixed": {
                "sql_queries": cleaned_fixed_sql_queries,
                "comments": cleaned_fixed_comments,
                "notes_for_visualizer": fixed_notes_for_visualizer,
                "notes_for_evaluator": fixed_notes_for_evaluator,
            },
        }

    def evaluate_query(
        self,
        selection: Dict[str, Any],
        plan: Dict[str, Any], 
        results: Dict[str, Any]
    ) -> Dict[str, Any]:
        
        prompt = self._build_prompt(selection,plan,results)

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

        query = self._extract_query(raw_text)
        return query