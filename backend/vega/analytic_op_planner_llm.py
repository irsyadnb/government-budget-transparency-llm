# ./backend/vega/analytic_op_planner_llm.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Semantic Layer – Analytic Operation Planner (LLM)
#
# Fungsi:
# - Menjadi "otak simbolik" di atas AnalyticDataset.
# - Menerima:
#     * selection / intent JSON (hasil IntentNormalizer + AccountSelector)
#     * analytic_schema_summary (ringkasan dimensi & metric AnalyticDataset)
# - Mengembalikan:
#     * analytic_op_plan: JSON kecil yang berisi langkah-langkah operasi
#       deterministik yang boleh dieksekusi oleh operations_engine.
#
# Catatan penting:
# - LLM TIDAK melihat rows data mentah.
# - LLM hanya boleh memilih dari vocab operasi yang sudah didefinisikan.
# - Semua nama dimensi yang dipakai HARUS berasal dari analytic_schema_summary.
#
# Rencana integrasi:
#   analytic_dataset = build_analytic_dataset(selection, execution_results)
#   schema_summary   = build_analytic_schema_summary(analytic_dataset)
#   analytic_op_plan = plan_analytic_operations(selection, schema_summary)
#   dataset_after    = apply_operations(selection, analytic_dataset, analytic_op_plan)

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from google import genai
from google.genai import types

AnalyticOpPlan = Dict[str, Any]

# Vocab operasi yang boleh dipakai LLM.
# Penting: operations_engine HARUS punya implementasi deterministik
# untuk setiap op di sini.
ALLOWED_OPS: List[str] = [
    "filter_time_range",
    "filter_dim_values",
    "define_region_groups",
    "aggregate",
    "compute_share_of_total",
    "top_n_by_dim",
    "compute_growth_over_time",
    "mark_value_unit",
]


def _load_planner_context_md() -> str:
    """
    Membaca dokumen konteks LLM untuk Analytic Operation Planner dari:
      ./external_knowledge/analytic_op_planner_context.md
    (relatif ke ./backend)
    """
    this_file = Path(__file__).resolve()
    backend_dir = this_file.parent.parent  # ../backend dari ./backend/vega
    ctx_path = backend_dir / "external_knowledge" / "analytic_op_planner_context.md"

    if not ctx_path.exists():
        raise FileNotFoundError(
            f"Context MD untuk analytic_op_planner tidak ditemukan: {ctx_path}"
        )

    return ctx_path.read_text(encoding="utf-8")


def _init_client(model_name: str) -> genai.Client:
    """
    Inisialisasi client Gemini.
    """
    load_dotenv()
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError(
            "GOOGLE_API_KEY atau GEMINI_API_KEY tidak ditemukan di environment/.env "
            "(diperlukan untuk analytic_op_planner_llm)."
        )
    client = genai.Client(api_key=api_key)
    return client


def _summarize_selection_for_llm(selection: Dict[str, Any]) -> Dict[str, Any]:
    """
    Ringkas selection / intent ke bentuk yang lebih kecil untuk dikirim ke LLM.
    Hanya field penting yang menyentuh operasi analitik & filter.
    """
    if not isinstance(selection, dict):
        return {}

    return {
        "query_original": selection.get("query_original") or selection.get("query"),
        "query_normalized": selection.get("query_normalized"),
        "operations": selection.get("operations"),
        "time": selection.get("time"),
        "regions": selection.get("regions"),
        "constraints": selection.get("constraints"),
        "top_n": selection.get("top_n"),
        "visualization_hint": selection.get("visualization_hint"),
    }


def _build_prompt(
    selection: Dict[str, Any],
    analytic_schema_summary: Dict[str, Any],
) -> str:
    """
    Susun prompt untuk LLM Analytic Operation Planner.

    Input yang dikirim:
      - context_md     : instruksi panjang di analytic_op_planner_context.md
      - selection_trim : ringkasan intent/selection
      - schema_summary : ringkasan AnalyticDataset (dimensi, cardinality, dll.)
      - allowed_ops    : daftar operasi yang boleh digunakan
      - plan_schema    : contoh bentuk JSON plan yang diinginkan
    """
    context_md = _load_planner_context_md()
    selection_trim = _summarize_selection_for_llm(selection)

    payload = {
        "selection": selection_trim,
        "analytic_schema_summary": analytic_schema_summary,
        "allowed_operations": ALLOWED_OPS,
        "plan_schema": {
            "version": 1,
            "fields": {
                "effective_operations": "subset dari selection.operations yang benar-benar akan dieksekusi",
                "value_unit": "misalnya 'idr_raw' atau 'idr_billion' atau 'percent'",
                "steps": [
                    {
                        "op": "nama operasi, salah satu dari allowed_operations",
                        "params": "field lain tergantung op",
                    }
                ],
            },
        },
    }

    payload_json = json.dumps(payload, ensure_ascii=False, indent=2)

    prompt = f"""
{context_md}

==============================
INPUT UNTUK ANDA
==============================

Berikut ringkasan intent/selection dan ringkasan schema AnalyticDataset, serta
daftar operasi deterministik yang boleh Anda rencanakan.

{payload_json}

==============================
TUGAS ANDA
==============================

Berdasarkan informasi di atas:

1. Putuskan operasi analitik apa saja yang secara logis perlu dijalankan
   untuk menjawab intent pengguna, dengan SYARAT:
   - HANYA menggunakan operasi dalam "allowed_operations".
   - Tidak melakukan perhitungan yang mustahil dari schema_summary.
   - Tidak mengasumsikan dimensi yang tidak ada di schema.

2. Susun sebuah rencana operasi (analytic_op_plan) dalam bentuk JSON dengan struktur:

{{
  "version": 1,
  "effective_operations": ["trend", "compare_groups", ...],  // subset/logical ops
  "value_unit": "idr_raw" | "idr_billion" | "percent" | "other",
  "steps": [
    {{
      "op": "filter_time_range",
      "time_dim": "year",
      "from": 2011,
      "to": 2020
    }},
    {{
      "op": "define_region_groups",
      "source_dim": "region",
      "new_dim": "region_group",
      "groups": [
        {{
          "label": "DKI Jakarta",
          "include": {{"region_in": ["Provinsi DKI Jakarta"]}},
          "exclude": {{}}
        }},
        {{
          "label": "Jawa Tengah (tanpa Kota Semarang)",
          "include": {{"region_in": ["Provinsi Jawa Tengah"]}},
          "exclude": {{"region_in": ["Kota Semarang"]}}
        }}
      ],
      "fallback_bucket": null
    }},
    {{
      "op": "aggregate",
      "group_by": ["year", "region_group", "jenis"],
      "agg": "sum",
      "value_field": "value"
    }},
    {{
      "op": "mark_value_unit",
      "value_unit": "idr_billion",
      "scale": 1000000000.0
    }}
  ]
}}

3. Sesuaikan langkah-langkah di atas dengan intent & schema yang diberikan.
   Jika ada operasi di selection.operations yang TIDAK dapat dieksekusi
   (misalnya `share` tapi tidak ada informasi total), abaikan saja dengan aman.

4. Jangan menambahkan jenis operasi baru di luar allowed_operations.

5. Gunakan NAMA DIMENSI dari analytic_schema_summary.dims.*.name
   (misal "year", "region", "jenis", "measure") ketika menyusun plan.

FORMAT KELUARAN:
- HANYA sebuah objek JSON seperti contoh di atas.
- TANPA teks tambahan di luar objek JSON.
"""
    return prompt


def _extract_plan_json(raw_text: str) -> AnalyticOpPlan:
    """
    Parse keluaran LLM yang seharusnya berupa JSON analytic_op_plan.

    Meng-handle kasus:
    - dibungkus ```json ... ```
    - ada teks lain sebelum/sesudah JSON.
    """
    text = raw_text.strip()
    if text.startswith("```"):
        # buang ```json / ``` dan penutupnya
        text = text.lstrip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()
        if text.endswith("```"):
            text = text[:-3].strip()

    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError(f"Tidak ditemukan JSON valid dalam respons LLM analytic_op_planner: {text!r}")

    json_str = text[start : end + 1]
    data = json.loads(json_str)

    # Sedikit normalisasi lembut
    if "version" not in data:
        data["version"] = 1
    if "steps" not in data or not isinstance(data["steps"], list):
        data["steps"] = []
    if "effective_operations" not in data or not isinstance(data["effective_operations"], list):
        data["effective_operations"] = []

    return data


def plan_analytic_operations(
    selection: Dict[str, Any],
    analytic_schema_summary: Dict[str, Any],
    model_name: str = "gemini-2.5-flash-lite",
) -> AnalyticOpPlan:
    """
    Titik masuk utama untuk Analytic Operation Planner (LLM).

    Input:
      - selection               : JSON intent / selection
      - analytic_schema_summary : ringkasan AnalyticDataset (dimensi, cardinality, metric, dll.)
      - model_name              : nama model Gemini

    Output:
      analytic_op_plan: dict yang bisa dieksekusi oleh operations_engine.apply_operations.

      Contoh minimal:
      {
        "version": 1,
        "effective_operations": ["compare_groups", "trend"],
        "value_unit": "idr_billion",
        "steps": [
          { "op": "filter_time_range", ... },
          { "op": "aggregate", ... },
          { "op": "mark_value_unit", ... }
        ]
      }

    Jika parsing output LLM gagal, fungsi ini akan mengembalikan plan "identity":
      - tidak ada steps (dataset tidak diubah),
      - value_unit diasumsikan "idr_raw".
    """
    # Safety: kalau schema summary kosong, langsung identitas
    if not analytic_schema_summary:
        return {
            "version": 1,
            "effective_operations": selection.get("operations") or [],
            "value_unit": "idr_raw",
            "steps": [],
        }

    client = _init_client(model_name=model_name)
    prompt = _build_prompt(selection=selection, analytic_schema_summary=analytic_schema_summary)

    resp = client.models.generate_content(
        model=model_name,
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0.3,
            top_p=0.9,
            top_k=32,
        ),
    )

    raw_text: Optional[str] = getattr(resp, "text", None)
    if not raw_text:
        # fallback: kumpulkan dari candidates
        parts: List[str] = []
        try:
            for c in resp.candidates or []:
                for p in c.content.parts:
                    if hasattr(p, "text") and p.text:
                        parts.append(p.text)
            raw_text = "\n".join(parts).strip()
        except Exception as e:
            # Sebagai fallback terakhir: return plan identity
            return {
                "version": 1,
                "effective_operations": selection.get("operations") or [],
                "value_unit": "idr_raw",
                "steps": [],
                "llm_error": f"cannot_extract_text: {e}",
            }

    try:
        plan = _extract_plan_json(raw_text)
        # Pastikan value_unit terisi
        if not plan.get("value_unit"):
            plan["value_unit"] = "idr_raw"
        return plan
    except Exception as e:
        # Fallback: plan identity + ada metadata error
        return {
            "version": 1,
            "effective_operations": selection.get("operations") or [],
            "value_unit": "idr_raw",
            "steps": [],
            "llm_error": f"parse_error: {e}",
            "llm_raw": raw_text,
        }


__all__ = ["plan_analytic_operations", "ALLOWED_OPS"]
