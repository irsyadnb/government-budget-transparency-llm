#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import json
import os
import re
from typing import Any, Dict, List

from dotenv import load_dotenv
from google import genai
from google.genai import types


class SQLEvaluator:
    """
    Evaluator LLM untuk:
    - menilai apakah hasil eksekusi tiap query sudah masuk akal,
    - memutuskan perlu perbaikan atau query tambahan,
    - mengusulkan query pengganti / tambahan jika perlu.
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

    # ------------------------------------------------------------------
    # Util: render sample rows
    # ------------------------------------------------------------------
    @staticmethod
    def _rows_to_markdown_sample(rows, cols, max_rows: int = 10) -> str:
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

    # ------------------------------------------------------------------
    # Prompt builder
    # ------------------------------------------------------------------
    def _build_prompt(
        self,
        selection: Dict[str, Any],
        planner_output: Dict[str, Any],
        results: Dict[str, Any],
        expected_queries: int,
    ) -> str:
        selection_json = json.dumps(selection, ensure_ascii=False, indent=2)
        planner_json = json.dumps(planner_output, ensure_ascii=False, indent=2)

        # hasil eksekusi → markdown + ringkasan error
        parts: List[str] = []
        for key in sorted(results.keys(), key=lambda k: int(k)):
            data = results[key]
            raw_sql = data.get("raw_sql") or ""
            validated_sql = data.get("validated_sql") or ""
            err = data.get("error")
            rows = data.get("rows")
            cols = data.get("cols")

            table_md = self._rows_to_markdown_sample(rows, cols, max_rows=10)
            err_str = str(err) if err is not None else "(tidak ada error)"

            parts.append(
                f"### Query #{key}\n"
                f"RAW SQL     : {raw_sql}\n"
                f"SAFE SQL    : {validated_sql}\n"
                f"ERROR       : {err_str}\n"
                f"SAMPEL DATA :\n\n{table_md}\n"
            )

        sample_block = "\n\n".join(parts)

        instructions = f"""
Anda adalah asisten teknis yang mengevaluasi HASIL EKSEKUSI KUERI SQL APBD.

Pipeline:
  natural language → intent JSON → RAG akun → pemilihan akun → SQL planner →
  eksekusi DuckDB → **SQL evaluator (ANDA)** → visualizer vega

Jumlah kueri yang dievaluasi: {expected_queries}.

Untuk SETIAP kueri SQL yang dieksekusi, Anda harus:
- Menentukan apakah kueri dan hasilnya sudah "OK" (sesuai niat selection dan planner) atau tidak.
- Menjelaskan alasan singkat (per kueri) di `comments_ok`.
- Jika ada kueri yang perlu diperbaiki atau perlu kueri tambahan, isi bagian `fixed`.

Batasan:
- Jangan mengusulkan query yang mengubah data (tidak boleh INSERT/UPDATE/DELETE/DDL).
- Query yang diusulkan di `fixed.sql_queries` HARUS berupa SELECT DuckDB yang read-only.
- Query yang diusulkan HARUS mengembalikan baris mentah (tanpa agregasi SUM/COUNT/AVG/MIN/MAX/GROUP BY).
- Jangan mengasumsikan tabel/kolom di luar skema `fact_apbd`, `dim_account`, `dim_region`.

SKEMA OUTPUT JSON (SATU OBJEK SAJA):

{{
  "sql_queries_ok": [boolean],          // panjang HARUS = {expected_queries}
  "comments_ok": [string],              // panjang HARUS = {expected_queries}
  "notes_for_visualizer": string,       // penjelasan global untuk LLM visualizer

  "fixed": {{
    "sql_queries": [string] | null,       // boleh kosong/null jika tidak perlu perbaikan
    "comments": [string] | null,          // penjelasan per kueri fixed (boleh kosong/null)
    "notes_for_visualizer": string | null,
    "notes_for_evaluator": string | null
  }}
}}

Aturan penting:
- Jika Anda ingin memberikan penilaian GLOBAL yang sama untuk semua kueri,
  tetap tuliskan {expected_queries} elemen di `sql_queries_ok` dan `comments_ok`
  (boleh nilai/teks yang sama diulang).
- Jangan mengembalikan teks di luar objek JSON.
- Jangan gunakan blok ``` di output.

==============================
HASIL PEMILIHAN AKUN (SELECTION)
==============================

{selection_json}

==============================
HASIL SQL PLANNER
==============================

{planner_json}

==============================
SAMPEL HASIL EKSEKUSI KUERI
==============================

{sample_block}

==============================
OUTPUT JSON
==============================

Tuliskan HANYA satu objek JSON sesuai skema di atas:
"""
        return instructions

    # ------------------------------------------------------------------
    # JSON extractor + normalization
    # ------------------------------------------------------------------
    def _extract_query(self, raw_text: str, expected_queries: int) -> Dict[str, Any]:
        text = raw_text.strip()

        # Bersihkan blok markdown kalau LLM bandel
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
        fixed = data.get("fixed") or {}

        # Helper untuk normalisasi list
        def normalize_list(
            value,
            expected_len: int,
            name: str,
            elem_type,
        ):
            # Jika langsung satu nilai (bukan list): broadcast
            if isinstance(value, elem_type):
                return [value] * expected_len

            if not isinstance(value, list) or len(value) == 0:
                raise ValueError(
                    f"Field '{name}' harus berupa list non-kosong atau satu {elem_type.__name__} untuk di-broadcast."
                )

            # Jika panjang = 1 dan expected_len > 1 → broadcast
            if len(value) == 1 and expected_len > 1:
                v = value[0]
                if not isinstance(v, elem_type):
                    raise ValueError(
                        f"Elemen tunggal di '{name}' harus bertipe {elem_type.__name__}."
                    )
                return [v] * expected_len

            if len(value) != expected_len:
                raise ValueError(
                    f"Panjang '{name}' ({len(value)}) tidak sama dengan jumlah hasil eksekusi ({expected_len})."
                )

            cleaned = []
            for idx, v in enumerate(value):
                if not isinstance(v, elem_type):
                    raise ValueError(
                        f"Elemen ke-{idx} di '{name}' harus bertipe {elem_type.__name__}."
                    )
                cleaned.append(v)
            return cleaned

        # Normalisasi sql_queries_ok dan comments_ok
        sql_queries_ok_norm = normalize_list(
            sql_queries_ok,
            expected_queries,
            "sql_queries_ok",
            bool,
        )
        comments_ok_norm_raw = normalize_list(
            comments_ok,
            expected_queries,
            "comments_ok",
            str,
        )
        comments_ok_norm = [c.strip() for c in comments_ok_norm_raw]

        # notes_for_visualizer (top-level): string wajib, default ""
        if not isinstance(notes_for_visualizer, str):
            notes_for_visualizer = "" if notes_for_visualizer is None else str(notes_for_visualizer)
        notes_for_visualizer = notes_for_visualizer.strip()

        # fixed: semua opsional
        fixed_sql_queries = fixed.get("sql_queries")
        fixed_comments = fixed.get("comments")
        fixed_notes_for_visualizer = fixed.get("notes_for_visualizer")
        fixed_notes_for_evaluator = fixed.get("notes_for_evaluator")

        # fixed.sql_queries: boleh None/empty, kalau ada → list[str]
        cleaned_fixed_sql_queries = None
        if fixed_sql_queries is not None:
            if not isinstance(fixed_sql_queries, list):
                raise ValueError("Field 'fixed.sql_queries' (jika ada) harus berupa list[string].")
            cleaned_fixed_sql_queries = []
            for idx, q in enumerate(fixed_sql_queries):
                if not isinstance(q, str):
                    raise ValueError(f"Elemen ke-{idx} di 'fixed.sql_queries' harus berupa string.")
                cleaned_fixed_sql_queries.append(q.strip())

        # fixed.comments: boleh None/empty, kalau ada → list[str]
        cleaned_fixed_comments = None
        if fixed_comments is not None:
            if not isinstance(fixed_comments, list):
                raise ValueError("Field 'fixed.comments' (jika ada) harus berupa list[string].")
            cleaned_fixed_comments = []
            for idx, c in enumerate(fixed_comments):
                if not isinstance(c, str):
                    raise ValueError(f"Elemen ke-{idx} di 'fixed.comments' harus berupa string.")
                cleaned_fixed_comments.append(c.strip())

        # fixed.notes_for_visualizer / notes_for_evaluator: string atau None
        if fixed_notes_for_visualizer is not None and not isinstance(fixed_notes_for_visualizer, str):
            fixed_notes_for_visualizer = str(fixed_notes_for_visualizer)
        if isinstance(fixed_notes_for_visualizer, str):
            fixed_notes_for_visualizer = fixed_notes_for_visualizer.strip()

        if fixed_notes_for_evaluator is not None and not isinstance(fixed_notes_for_evaluator, str):
            fixed_notes_for_evaluator = str(fixed_notes_for_evaluator)
        if isinstance(fixed_notes_for_evaluator, str):
            fixed_notes_for_evaluator = fixed_notes_for_evaluator.strip()

        return {
            "sql_queries_ok": sql_queries_ok_norm,
            "comments_ok": comments_ok_norm,
            "notes_for_visualizer": notes_for_visualizer,
            "fixed": {
                "sql_queries": cleaned_fixed_sql_queries,
                "comments": cleaned_fixed_comments,
                "notes_for_visualizer": fixed_notes_for_visualizer,
                "notes_for_evaluator": fixed_notes_for_evaluator,
            },
        }

    # ------------------------------------------------------------------
    # Public entrypoint
    # ------------------------------------------------------------------
    def evaluate_query(
        self,
        selection: Dict[str, Any],
        planner_output: Dict[str, Any],
        results: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        selection      : hasil AccountSelector (selection JSON).
        planner_output : hasil SQLPlanner (dict dengan sql_queries, comments, dst).
        results        : dict hasil eksekusi DuckDB dari SQLExecutor; key = str(index),
                         value = {{
                           "raw_sql": str,
                           "validated_sql": str,
                           "rows": list[tuple],
                           "cols": list[str],
                           "row_count": int,
                           "error": str|None,
                         }}
        """
        expected_queries = len(results)

        prompt = self._build_prompt(
            selection=selection,
            planner_output=planner_output,
            results=results,
            expected_queries=expected_queries,
        )

        resp = self.client.models.generate_content(
            model=self.model_name,
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.0,
                top_p=0.0,
                top_k=1,
                max_output_tokens=2048,
            ),
        )

        raw_text = getattr(resp, "text", None)
        if not raw_text:
            try:
                parts: List[str] = []
                for cand in resp.candidates:
                    for p in cand.content.parts:
                        if hasattr(p, "text") and p.text:
                            parts.append(p.text)
                raw_text = "\n".join(parts).strip()
            except Exception as e:
                raise RuntimeError(f"Tidak dapat mengekstrak teks dari respons Gemini: {e}")

        parsed = self._extract_query(raw_text, expected_queries=expected_queries)
        return parsed
