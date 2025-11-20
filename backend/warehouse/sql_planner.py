
import json
import os
import re
from typing import Any, Dict, List

from dotenv import load_dotenv
from google import genai


class SQLPlanner:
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

    def _build_prompt(self, selection: Dict[str, Any]) -> str:
        selection_json = json.dumps(selection, ensure_ascii=False, indent=2)

        instructions = f"""
Anda adalah asisten teknis yang bertugas untuk MERENCANAKAN kueri SQL berdasarkan hasil PEMILIHAN AKUN APBD yang diberikan. Anda bekerja di tengah pipeline:

  natural language → intent json → RAG akun → PEMILIHAN AKUN → QUERY PLANNER SQL → eksekusi query → evaluator SQL → visualisasi vega

Data yang Anda miliki:
1) Hasil PEMILIHAN AKUN dalam bentuk JSON, yang berisi perintah yang perlu diterjemahkan menjadi kueri SQL 
2) Skema BASIS DATA

TUGAS ANDA:
- BACA PERINTAH, DAFTAR AKUN, dan CATATAN yang diberikan pada hasil PEMILIHAN AKUN
  - PERINTAH terkandung dalam atribut "query_normalized"
  - DAFTAR AKUN terkandung dalam atribut "selected_accounts" 
    - NILAI AKUN DI BASIS DATA terkandung dalam atribut "nilai_di_basis_data" 
  - CATATAN terkandung dalam atribut "notes_for_sql_planner"
- BACA SKEMA BASIS DATA yang tersedia
- UBAH PERINTAH yang diberikan menjadi KUERI-KUERI SQL berdasarkan SKEMA BASIS DATA yang diberikan

BATASAN PENTING:
- ABAIKAN instruksi yang ditujukan untuk tahap selanjutnya, terutama instruksi terkait VISUALISASI
- JANGAN memberikan kueri SQL yang berisi PERINTAH MODIFIKASI terhadap BASIS DATA, seperti perintah INSERT, UPDATE, DELETE, DROP, dan seterusnya
- JANGAN mengasumsikan keberadaan FIELD atau TABEL di luar SKEMA yang diberikan
- JANGAN lakukan JOIN apabila tidak dibutuhkan
- HANYA lakukan AGREGASI yang bersifat sederhana atau lebih mudah dilakukan di basis data dibandingkan di vega
- KUERI SQL hanya boleh MENGEMBALIKAN BARIS-BARIS DATA MENTAH, tanpa pemrosesan lebih lanjut 
- KUERI SQL harus MENGEMBALIKAN SELURUH KOLOM yang dibutuhkan
- KUERI SQL harus MAMPU DIJALANKAN dalam BASIS DATA DUCKDB
- KUERI SQL harus efisien, relatif sederhana, dan ditulis dalam satu baris (tanpa karakter newline)
- KUERI SQL boleh dipisah menjadi BEBERAPA KUERI yang LEBIH KECIL jika dibutuhkan atau jika hasilnya akan lebih sederhana
- KUERI SQL harus dapat berdiri sendiri

SKEMA JSON OUTPUT YANG DIINGINKAN (SATU OBJEK SAJA):

{{
  "sql_queries": [string],
  "comments": [string],             // JELASKAN hasil yang diharapkan dari masing-masing kueri
  "notes_for_visualizer": string    // JELASKAN hal-hal yang perlu diketahui oleh LLM yang akan membuat skema vega untuk visualisasi
  "notes_for_evaluator": string     // JELASKAN hal-hal yang perlu diketahui oleh LLM yang akan mengevaluasi kueri dan (sampel) hasil eksekusinya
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

        sql_queries = data.get("sql_queries")
        comments = data.get("comments")
        notes_for_visualizer = data.get("notes_for_visualizer")
        notes_for_evaluator = data.get("notes_for_evaluator")

        # Validasi sql_queries: harus list[str] dan tidak kosong
        if not isinstance(sql_queries, list) or not sql_queries:
            raise ValueError("Field 'sql_queries' harus berupa list dan tidak boleh kosong.")

        cleaned_sql_queries = []
        for q in sql_queries:
            if not isinstance(q, str) or not q.strip():
                raise ValueError("Setiap elemen di 'sql_queries' harus berupa string SQL yang tidak kosong.")
            cleaned_sql_queries.append(q.strip())

        # Validasi comments: harus list[str] dan panjang sama dengan sql_queries
        if not isinstance(comments, list) or len(comments) != len(sql_queries):
            raise ValueError("Field 'comments' harus berupa list dengan panjang yang sama dengan 'sql_queries'.")

        cleaned_comments = []
        for c in comments:
            if not isinstance(c, str):
                raise ValueError("Setiap elemen di 'comments' harus berupa string.")
            cleaned_comments.append(c.strip())

        # Validasi notes_for_visualizer: harus string (boleh kosong, tapi wajib ada)
        if not isinstance(notes_for_visualizer, str):
            raise ValueError("Field 'notes_for_visualizer' harus berupa string.")

        notes_for_visualizer = notes_for_visualizer.strip()

                # Validasi notes_for_visualizer: harus string (boleh kosong, tapi wajib ada)
        if not isinstance(notes_for_evaluator, str):
            raise ValueError("Field 'notes_for_visualizer' harus berupa string.")

        notes_for_evaluator = notes_for_evaluator.strip()
        

        return {
            "sql_queries": cleaned_sql_queries,
            "comments": cleaned_comments,
            "notes_for_visualizer": notes_for_visualizer,
            "notes_for_evaluator": notes_for_evaluator,
        }

    def create_query(
        self,
        selection: Dict[str, Any],
    ) -> Dict[str, Any]:
        
        prompt = self._build_prompt(selection)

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