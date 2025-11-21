# ./backend/warehouse/sql_evaluator.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import json
import os
import re
from typing import Any, Dict, List

from dotenv import load_dotenv
from google import genai


class SQLEvaluator:
    """
    Evaluator LLM untuk menilai hasil eksekusi kueri SQL:

    - Mengecek apakah tiap kueri sudah:
      * mengembalikan data (atau wajar kalau kosong),
      * konsisten dengan intent & selection (secara high-level),
      * menggunakan kolom/tabel yang tepat.

    - Jika ada kueri yang bermasalah, boleh mengusulkan:
      * kueri pengganti,
      * kueri tambahan.

    Output:
    {
      "sql_queries_ok": [bool],        # satu elemen per query yang dievaluasi
      "comments_ok": [string],         # penjelasan per query
      "notes_for_visualizer": string,

      "fixed": {
        "sql_queries": [string],       # boleh kosong (tidak ada perbaikan/kueri tambahan)
        "comments": [string],          # komentar untuk kueri perbaikan/tambahan
        "notes_for_visualizer": string,
        "notes_for_evaluator": string
      }
    }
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
    def _rows_to_markdown_sample(result_entry: Dict[str, Any], max_rows: int = 10) -> str:
        """
        Render satu entri hasil eksekusi (rows/cols/error) menjadi tabel markdown kecil.
        """
        error = result_entry.get("error")
        rows = result_entry.get("rows")
        cols = result_entry.get("cols")

        if error:
            return f"_(error saat eksekusi: {error})_"

        if not rows:
            return "_(tidak ada data)_"

        if not cols:
            first_row = rows[0]
            num_cols = len(first_row) if first_row is not None else 0
            if num_cols == 0:
                return "_(tidak ada data)_"
            cols = [f"col_{i+1}" for i in range(num_cols)]

        sample = rows[:max_rows]

        header = "| " + " | ".join(cols) + " |"
        sep = "| " + " | ".join(["---"] * len(cols)) + " |"

        lines = []
        for r in sample:
            vals = [str(v).replace("|", "\\|") for v in r]
            line = "| " + " | ".join(vals) + " |"
            lines.append(line)

        table = "\n".join([header, sep] + lines)
        return table

    def _build_prompt(
        self,
        selection: Dict[str, Any],
        planner_output: Dict[str, Any],
        results: Dict[str, Any],
    ) -> str:
        """
        Bangun prompt evaluasi:

        - selection_json    → hasil account_selector (intent + selected_accounts).
        - planner_output    → output SQLPlanner (sql_queries + comments).
        - results           → dict {"0": {rows, cols, error, ...}, ...} dari executor
                              untuk kueri yang BENAR-BENAR dieksekusi (awal/perbaikan).
        """
        selection_json = json.dumps(selection, ensure_ascii=False, indent=2)
        plan_json = json.dumps(planner_output, ensure_ascii=False, indent=2)

        parts: List[str] = []
        if results:
            for key in sorted(results.keys(), key=lambda x: int(x)):
                data = results[key]
                md = self._rows_to_markdown_sample(data, max_rows=10)
                parts.append(f"### Query {key}\n{md}")
            sample_markdown = "\n\n".join(parts)
        else:
            sample_markdown = "_(tidak ada hasil eksekusi yang bisa dievaluasi)_"

        instructions = f"""
Anda adalah asisten teknis yang bertugas untuk MENGEVALUASI kueri SQL berdasarkan:

1) HASIL PEMILIHAN AKUN (selection JSON),
2) OUTPUT SQL PLANNER (daftar kueri mentah + komentar),
3) SAMPEL HASIL EKSEKUSI (rows/cols/error) untuk setiap kueri.

Anda bekerja di tengah pipeline:

  natural language → intent json → RAG akun → PEMILIHAN AKUN
  → SQL PLANNER → EKSEKUSI (DuckDB) → **SQL EVALUATOR (Anda)**
  → vega + LLM visualizer

TUGAS ANDA (untuk SETIAP kueri yang dievaluasi):

- Tentukan apakah kueri "oke" untuk dilanjutkan ke tahap visualisasi:
  * Apakah tabel & kolom yang digunakan sudah relevan dengan selection?
  * Apakah hasil eksekusi masuk akal (boleh saja kosong jika wajar)?
  * Apakah kueri terlalu rumit / tidak efisien / tidak sesuai batasan?

- Jika kueri TIDAK oke:
  * Usulkan kueri pengganti yang lebih tepat dan tetap read-only.
  * Jika perlu, usulkan kueri tambahan (misalnya memecah kueri besar).

BATASAN PENTING (SAMA SEPERTI PLANNER & EXECUTOR):

- HANYA boleh mengusulkan kueri SELECT read-only (DuckDB).
- Jangan gunakan INSERT/UPDATE/DELETE/CREATE/ALTER/DROP/MERGE/GRANT/REVOKE, dsb.
- Jangan mengasumsikan tabel/kolom di luar skema yang diberikan.
- Jangan melakukan agregasi berat (SUM/COUNT/AVG/...) jika bisa dilakukan di tahap visualisasi.
- Kueri harus sederhana, satu baris (tanpa newline), dan bisa langsung dijalankan di DuckDB.

SKEMA JSON OUTPUT YANG DIINGINKAN (SATU OBJEK SAJA):

{{
  "sql_queries_ok": [boolean],          // satu elemen per kueri yang dievaluasi (sesuai urutan hasil eksekusi)
  "comments_ok": [string],              // penjelasan singkat per kueri
  "notes_for_visualizer": string,       // catatan global untuk tahap visualisasi

  "fixed": {{
    "sql_queries": [string],            // kueri pengganti / tambahan; boleh [] jika tidak perlu
    "comments": [string],               // penjelasan untuk masing-masing kueri di atas; boleh []
    "notes_for_visualizer": string,     // catatan tambahan untuk visualizer; boleh string kosong
    "notes_for_evaluator": string       // catatan kalau pipeline akan dievaluasi ulang; boleh string kosong
  }}
}}

FORMAT KELUARAN:
- Kembalikan HANYA SATU objek JSON.
- TANPA penjelasan di luar JSON.
- TANPA blok ```.

==============================
HASIL PEMILIHAN AKUN (selection)
==============================

{selection_json}

==============================
HASIL SQL PLANNER (raw output)
==============================

{plan_json}

==============================
SAMPEL HASIL EKSEKUSI (per query)
==============================

{sample_markdown}

==============================
SKEMA BASIS DATA
==============================

1. TABEL fact_apbd 

| column | type    | penjelasan |
|---|---|---|
| tahun             | BIGINT  | Tahun poin anggaran |
| jenis             | VARCHAR | "Realisasi" atau "Anggaran" |
| provinsi          | VARCHAR | Nama provinsi, diawali "Provinsi" |
| namapemda_std     | VARCHAR | Nama daerah, diawali "Provinsi"/"Kab."/"Kota" |
| pulau             | VARCHAR | Nama pulau, misal "Jawa" atau "Sumatera" |
| account_key       | VARCHAR | Nilai akun, sama dengan "nilai_di_basis_data" |
| value_idr         | BIGINT  | Nilai anggaran dalam Rupiah |
| row_count         | INTEGER | - |
| duplicate_collapsed | BOOLEAN | - |
| account_granularity | VARCHAR | Tingkat granularitas akun di fact |
| region_level      | VARCHAR | Tingkat administrasi daerah ("provinsi"/"kabkota") |
| first_year_seen   | INTEGER | Tahun pertama akun serupa muncul untuk daerah tsb |
| region_unstable   | BOOLEAN | True jika daerah mengalami pemekaran/penggabungan |
| flags_dq          | VARCHAR | Catatan kualitas data |

2. TABEL dim_account

| column       | type    | penjelasan |
|---|---|---|
| level1       | VARCHAR | Akun tingkat 1 yang menaungi akun anggaran |
| level2a      | VARCHAR | Akun tingkat 2a |
| level3a      | VARCHAR | Akun tingkat 3a |
| account_key  | VARCHAR | Nilai akun; join ke fact_apbd.account_key |
| label_short  | VARCHAR | Label singkat akun |
| account_depth| INTEGER | Kedalaman akun (1/2/3) |

3. TABEL dim_region

| column         | type    | penjelasan |
|---|---|---|
| provinsi       | VARCHAR | Nama provinsi, diawali "Provinsi" |
| namapemda_std  | VARCHAR | Nama daerah (prov/kab/kota) |
| first_year_seen| INTEGER | Tahun pertama daerah muncul |
| last_year_seen | INTEGER | Tahun terakhir daerah muncul |
| pulau          | VARCHAR | Nama pulau |

==============================
OUTPUT JSON
==============================

Hanya tulis satu objek JSON sesuai skema di atas:
        """
        return instructions

    @staticmethod
    def _strip_markdown_fence(text: str) -> str:
        t = text.strip()
        if t.startswith("```"):
            t = re.sub(r"^```[a-zA-Z0-9_+-]*", "", t).strip()
            if t.endswith("```"):
                t = t[: -3].strip()
        return t

    def _extract_query(self, raw_text: str, expected_queries: int) -> Dict[str, Any]:
        """
        Parse output LLM → dict terstruktur + normalisasi default.
        """
        text = self._strip_markdown_fence(raw_text)

        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise ValueError(f"Tidak ditemukan JSON valid dalam respons LLM: {text!r}")

        json_str = text[start : end + 1]
        data = json.loads(json_str)

        sql_queries_ok = data.get("sql_queries_ok")
        comments_ok = data.get("comments_ok")
        notes_for_visualizer = data.get("notes_for_visualizer")
        fixed = (data.get("fixed") or {}) if isinstance(data.get("fixed"), dict) or data.get("fixed") is None else {}

        # --- Validasi & normalisasi top-level ---

        if not isinstance(sql_queries_ok, list):
            raise ValueError("Field 'sql_queries_ok' harus berupa list[bool].")

        if expected_queries > 0 and len(sql_queries_ok) != expected_queries:
            raise ValueError(
                f"Panjang 'sql_queries_ok' ({len(sql_queries_ok)}) tidak sama dengan "
                f"jumlah hasil eksekusi ({expected_queries})."
            )

        cleaned_sql_queries_ok: List[bool] = []
        for idx, v in enumerate(sql_queries_ok):
            if not isinstance(v, bool):
                raise ValueError(f"Elemen ke-{idx} di 'sql_queries_ok' harus berupa boolean.")
            cleaned_sql_queries_ok.append(v)

        if not isinstance(comments_ok, list):
            raise ValueError("Field 'comments_ok' harus berupa list[string].")

        if len(comments_ok) != len(sql_queries_ok):
            raise ValueError(
                "Panjang 'comments_ok' harus sama dengan panjang 'sql_queries_ok'."
            )

        cleaned_comments_ok: List[str] = []
        for idx, c in enumerate(comments_ok):
            if not isinstance(c, str):
                raise ValueError(f"Elemen ke-{idx} di 'comments_ok' harus berupa string.")
            cleaned_comments_ok.append(c.strip())

        if not isinstance(notes_for_visualizer, str):
            raise ValueError("Field 'notes_for_visualizer' harus berupa string.")
        notes_for_visualizer = notes_for_visualizer.strip()

        # --- fixed.* normalisasi ke bentuk aman ---

        fixed_sql_queries = fixed.get("sql_queries")
        fixed_comments = fixed.get("comments")
        fixed_notes_for_visualizer = fixed.get("notes_for_visualizer")
        fixed_notes_for_evaluator = fixed.get("notes_for_evaluator")

        # sql_queries: list[str] atau [].
        cleaned_fixed_sql_queries: List[str] = []
        if fixed_sql_queries is not None:
            if not isinstance(fixed_sql_queries, list):
                raise ValueError("Field 'fixed.sql_queries' (jika ada) harus berupa list[string].")
            for idx, q in enumerate(fixed_sql_queries):
                if not isinstance(q, str):
                    raise ValueError(f"Elemen ke-{idx} di 'fixed.sql_queries' harus berupa string.")
                cleaned_fixed_sql_queries.append(q.strip())

        # comments: list[str] atau [].
        cleaned_fixed_comments: List[str] = []
        if fixed_comments is not None:
            if not isinstance(fixed_comments, list):
                raise ValueError("Field 'fixed.comments' (jika ada) harus berupa list[string].")
            for idx, c in enumerate(fixed_comments):
                if not isinstance(c, str):
                    raise ValueError(f"Elemen ke-{idx} di 'fixed.comments' harus berupa string.")
                cleaned_fixed_comments.append(c.strip())

        # notes_for_visualizer / notes_for_evaluator: string atau "".
        if fixed_notes_for_visualizer is not None and not isinstance(
            fixed_notes_for_visualizer, str
        ):
            raise ValueError("Field 'fixed.notes_for_visualizer' (jika ada) harus berupa string.")
        if isinstance(fixed_notes_for_visualizer, str):
            fixed_notes_for_visualizer = fixed_notes_for_visualizer.strip()
        else:
            fixed_notes_for_visualizer = ""

        if fixed_notes_for_evaluator is not None and not isinstance(
            fixed_notes_for_evaluator, str
        ):
            raise ValueError("Field 'fixed.notes_for_evaluator' (jika ada) harus berupa string.")
        if isinstance(fixed_notes_for_evaluator, str):
            fixed_notes_for_evaluator = fixed_notes_for_evaluator.strip()
        else:
            fixed_notes_for_evaluator = ""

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
        planner_output: Dict[str, Any],
        results: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        selection      : output dari AccountSelector (JSON).
        planner_output : output dari SQLPlanner (JSON).
        results        : dict "id" → {rows, cols, error, ...} dari SQL executor
                         untuk kueri yang benar-benar dieksekusi (awal/perbaikan).

        Mengembalikan dict sesuai skema di docstring kelas.
        """
        expected_queries = len(results) if isinstance(results, dict) else 0
        prompt = self._build_prompt(selection, planner_output, results)

        resp = self.client.models.generate_content(
            model=self.model_name,
            contents=prompt,
        )

        raw_text = getattr(resp, "text", None)
        if not raw_text:
            try:
                parts = []
                for c in resp.candidates[0].content.parts:
                    if hasattr(c, "text") and c.text:
                        parts.append(c.text)
                raw_text = "\n".join(parts).strip()
            except Exception as e:
                raise RuntimeError(f"Tidak dapat mengekstrak teks dari respons Gemini: {e}")

        parsed = self._extract_query(raw_text, expected_queries=expected_queries)
        return parsed
