# ./backend/warehouse/sql_planner.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List

from dotenv import load_dotenv
from google import genai
from google.genai import types


def _load_rules_md() -> str:
    """
    Membaca dokumen aturan SQL planner dari:
      ./external_knowledge/sql_planner_context.md  (relatif ke ./backend)
    """
    this_file = Path(__file__).resolve()
    project_root = this_file.parent.parent  # ./backend
    rules_path = project_root / "external_knowledge" / "sql_planner_context.md"

    if not rules_path.exists():
        raise FileNotFoundError(
            f"Rules MD untuk SQL planner tidak ditemukan: {rules_path}"
        )

    return rules_path.read_text(encoding="utf-8")


class SQLPlanner:
    """
    Pembungkus pemanggilan LLM untuk merencanakan kueri SQL dari
    hasil pemilihan akun APBD (selection JSON).

    Input:
      - selection: hasil gabungan intent normalizer + account selector,
        kira-kira berisi:
        {
          "query_normalized": ...,
          "time": {...},
          "regions": {...},
          "constraints": {...},
          "operations": [...],
          "top_n": {...},
          "visualization_hint": {...},
          "selection_strategy": ...,
          "selected_accounts": [...],
          "notes_for_sql_planner": "..."
        }

    Output selalu satu dict dengan bentuk:

    {
      "sql_queries": [str, ...],
      "comments": [str, ...],
      "notes_for_visualizer": str,
      "notes_for_evaluator": str,
    }
    """

    def __init__(self, model_name: str = "gemini-2.5-flash"):
        load_dotenv()
        api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError(
                "GOOGLE_API_KEY atau GEMINI_API_KEY tidak ditemukan di environment/.env."
            )
        self.client = genai.Client(api_key=api_key)
        self.model_name = model_name
        self.rules_text = _load_rules_md()

    def _build_prompt(self, selection: Dict[str, Any]) -> str:
        """
        Menyusun prompt:
        - Bagian atas: aturan lengkap dari sql_planner_context.md
        - Diikuti JSON selection (hasil gabungan intent + selected_accounts)
        - Diakhiri instruksi singkat format output.
        """
        selection_json = json.dumps(selection, ensure_ascii=False, indent=2)

        bridge = """
==============================
INPUT: HASIL PEMILIHAN AKUN
==============================

Di bawah ini adalah satu objek JSON hasil pemilihan akun APBD dari tahap sebelumnya.
Objek ini SUDAH mencakup informasi waktu, wilayah, constraints, dan daftar akun.
Gunakan dokumen konteks di atas sebagai sumber aturan utama.

<SELECTION_JSON_START>
"""
        tail = """
<SELECTION_JSON_END>

==============================
INSTRUKSI KELUARAN
==============================

Berdasarkan selection JSON di atas dan aturan di dokumen konteks:

1. Rencanakan kueri SELECT DuckDB yang:
   - HANYA membaca data (read-only SELECT),
   - MENGEMBALIKAN baris mentah (tanpa agregasi SUM/COUNT/AVG/MIN/MAX/GROUP BY/HAVING/DISTINCT),
   - Ketika perlu filter hierarki akun (level1/level2a), gunakan subquery IN dengan SELECT DISTINCT,
     JANGAN gunakan JOIN langsung dengan dim_account untuk menghindari duplikasi,
   - Menggunakan field dan tabel yang ada di skema fact_apbd, dim_account, dim_region,
   - Mengikuti aturan deterministik di dokumen konteks:
     * DEFAULT: hanya SATU query yang mencakup semua akun dan wilayah.
     * HANYA jika selection.notes_for_sql_planner secara eksplisit
       meminta beberapa grup yang dipisah query, barulah buat >1 query.
     * Jangan menambah atau mengurangi jumlah query di luar aturan tersebut.

2. Keluaran HARUS berupa SATU objek JSON dengan skema persis:
   {
     "sql_queries": [string],
     "comments": [string],
     "notes_for_visualizer": string,
     "notes_for_evaluator": string
   }

3. Aturan format:
   - Tulis HANYA objek JSON tersebut (tanpa teks lain).
   - JANGAN gunakan blok ```.
   - Panjang list "comments" harus SAMA dengan panjang list "sql_queries".
   - Setiap elemen "sql_queries" adalah SATU statement SELECT DuckDB
     tanpa titik koma di akhir dan tanpa komentar.
"""
        return self.rules_text + bridge + selection_json + tail

    @staticmethod
    def _extract_query(raw_text: str) -> Dict[str, Any]:
        """
        Ekstrak objek JSON hasil LLM dan lakukan validasi tipis:
        - sql_queries: list[str] non-kosong
        - comments: list[str] dengan panjang sama
        - notes_for_visualizer / notes_for_evaluator: string
        """
        text = raw_text.strip()

        # Bersihkan blok markdown jika ada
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

        # sql_queries: list[str] non-kosong
        if not isinstance(sql_queries, list) or not sql_queries:
            raise ValueError("Field 'sql_queries' harus berupa list dan tidak boleh kosong.")

        cleaned_sql_queries: List[str] = []
        for q in sql_queries:
            if not isinstance(q, str) or not q.strip():
                raise ValueError(
                    "Setiap elemen di 'sql_queries' harus berupa string SQL SELECT yang tidak kosong."
                )
            # Hilangkan titik koma di akhir kalau LLM bandel
            q_clean = q.strip()
            if q_clean.endswith(";"):
                q_clean = q_clean[:-1].strip()
            cleaned_sql_queries.append(q_clean)

        # comments: list[str] dengan panjang sama
        if not isinstance(comments, list) or len(comments) != len(cleaned_sql_queries):
            raise ValueError(
                "Field 'comments' harus berupa list[string] dengan panjang yang sama dengan 'sql_queries'."
            )

        cleaned_comments: List[str] = []
        for c in comments:
            if not isinstance(c, str):
                raise ValueError("Setiap elemen di 'comments' harus berupa string.")
            cleaned_comments.append(c.strip())

        # notes_for_visualizer: string (boleh kosong)
        if not isinstance(notes_for_visualizer, str):
            raise ValueError("Field 'notes_for_visualizer' harus berupa string.")
        notes_for_visualizer = notes_for_visualizer.strip()

        # notes_for_evaluator: string (boleh kosong)
        if not isinstance(notes_for_evaluator, str):
            raise ValueError("Field 'notes_for_evaluator' harus berupa string.")
        notes_for_evaluator = notes_for_evaluator.strip()

        return {
            "sql_queries": cleaned_sql_queries,
            "comments": cleaned_comments,
            "notes_for_visualizer": notes_for_visualizer,
            "notes_for_evaluator": notes_for_evaluator,
        }

    @staticmethod
    def _enforce_filters_on_plan(
        selection: Dict[str, Any],
        plan: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Hard guard di Python:
        - Jika selection.time / selection.regions / selection.constraints ada,
          tapi LLM lupa menambahkan filter ke SQL, paksa ditambahkan di akhir WHERE.
        - Tidak menyentuh klausa yang sudah ada (deteksi via string sederhana).
        """
        time = selection.get("time") or {}
        regions = selection.get("regions") or {}
        constraints = selection.get("constraints") or {}

        from_year = time.get("from_year")
        to_year = time.get("to_year")

        include_pulau = regions.get("include_pulau") or []
        include_prov = regions.get("include_provinsi") or []
        include_namapemda = regions.get("include_namapemda") or []

        jenis = constraints.get("jenis")

        fixed_queries: List[str] = []
        for raw_sql in plan.get("sql_queries") or []:
            sql = raw_sql.strip()
            if not sql:
                fixed_queries.append(sql)
                continue

            upper = sql.upper()

            has_where = " WHERE " in upper or upper.endswith("WHERE")
            has_jenis = "F.JENIS" in upper
            has_tahun = "F.TAHUN" in upper
            has_pulau = "F.PULAU" in upper
            has_prov = "F.PROVINSI" in upper
            has_namapemda = "F.NAMAPEMDA_STD" in upper

            clauses: List[str] = []

            # 1) jenis
            if jenis in ("Anggaran", "Realisasi") and not has_jenis:
                clauses.append(f"f.jenis = '{jenis}'")

            # 2) tahun
            if (from_year is not None) and (to_year is not None) and not has_tahun:
                clauses.append(f"f.tahun BETWEEN {from_year} AND {to_year}")

            # 3) wilayah — hanya kalau selection memang punya include_*
            if (include_pulau or include_prov or include_namapemda) and not (
                has_pulau or has_prov or has_namapemda
            ):
                region_parts: List[str] = []
                if include_pulau:
                    vals = "', '".join(include_pulau)
                    region_parts.append(f"f.pulau IN ('{vals}')")
                if include_prov:
                    vals = "', '".join(include_prov)
                    region_parts.append(f"f.provinsi IN ('{vals}')")
                if include_namapemda:
                    vals = "', '".join(include_namapemda)
                    region_parts.append(f"f.namapemda_std IN ('{vals}')")
                if region_parts:
                    clauses.append("(" + " OR ".join(region_parts) + ")")

            if not clauses:
                fixed_queries.append(sql)
                continue

            extra = " AND ".join(clauses)
            if has_where:
                fixed_sql = sql + " AND " + extra
            else:
                fixed_sql = sql + " WHERE " + extra

            fixed_queries.append(fixed_sql)

        plan["sql_queries"] = fixed_queries
        return plan

    def create_query(
        self,
        selection: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Titik masuk utama:
        - Terima selection JSON (hasil gabungan intent + account_selector).
        - Bangun prompt + konteks MD.
        - Panggil LLM dengan konfigurasi deterministik.
        - Parse + validasi hasil JSON dari LLM.
        - Hard-guard: paksa filter jenis/tahun/wilayah mengikuti selection.
        """
        prompt = self._build_prompt(selection)

        resp = self.client.models.generate_content(
            model=self.model_name,
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.0,
                top_p=0.0,
                top_k=1,
                # max_output_tokens=2048,
            ),
        )

        raw_text = getattr(resp, "text", None)
        if not raw_text:
            try:
                parts: List[str] = []
                for p in resp.candidates[0].content.parts:
                    if hasattr(p, "text") and p.text:
                        parts.append(p.text)
                raw_text = "\n".join(parts).strip()
            except Exception as e:
                raise RuntimeError(f"Tidak dapat mengekstrak teks dari respons Gemini: {e}")

        plan = self._extract_query(raw_text)

        # Hard guard: paksa filter tahun/jenis/wilayah ikut selection
        plan = self._enforce_filters_on_plan(selection, plan)

        return plan
