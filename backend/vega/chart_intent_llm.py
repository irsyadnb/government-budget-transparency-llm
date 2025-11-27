# ./backend/vega/chart_intent_llm.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# LLM-based ChartIntent enricher untuk hook:
#
#   enrich_chart_intent_with_llm(
#       selection,
#       dataset,
#       base_chart_intent,
#       llm_enricher=ChartIntentLLMEnricher(...).enrich,
#   )
#
# Fungsi:
# - Menerima:
#     * selection               → intent/selection JSON (operations, time, regions, dst.)
#     * analytic_schema_summary → ringkasan schema analitik (dims + metric)
#     * base_chart_intent       → hasil rule-based _plan_chart_core
# - Meminta LLM:
#     * memperhalus pemilihan chart_type (masih dalam keluarga yang valid),
#     * memilih mana dimensi yang sebaiknya jadi primary_dim / series_dim / facet_dim,
#     * memberikan label yang lebih manusiawi (title, sumbu, legend).
# - Mengembalikan ChartIntent final yang tetap aman:
#     * tidak boleh bikin dimensi baru,
#     * tidak boleh menunjuk kolom yang tidak ada,
#     * tidak boleh mengubah value_unit / metric_field ke hal yang tidak valid.
#
# Catatan:
# - Konteks LLM diletakkan di:
#     ./backend/external_knowledge/chart_intent_llm_context.md

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

from dotenv import load_dotenv
from google import genai
from google.genai import types

ChartIntent = Dict[str, Any]


# ---------------------------------------------------------------------------
# Util: load context MD
# ---------------------------------------------------------------------------

def _load_chart_intent_context_md() -> str:
    """
    Membaca dokumen konteks LLM untuk chart intent enricher dari:
      ./external_knowledge/chart_intent_llm_context.md
    (relatif ke ./backend)
    """
    this_file = Path(__file__).resolve()
    backend_dir = this_file.parent.parent  # .../backend
    ctx_path = backend_dir / "external_knowledge" / "chart_intent_llm_context.md"

    if not ctx_path.exists():
        raise FileNotFoundError(
            f"Context MD untuk chart intent LLM tidak ditemukan: {ctx_path}"
        )

    return ctx_path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Util: parsing JSON dari respons LLM
# ---------------------------------------------------------------------------

def _extract_chart_intent_json(raw_text: str) -> Dict[str, Any]:
    """
    Parse keluaran LLM yang seharusnya JSON ChartIntent:

    {
      "chart_type": "...",
      "primary_dim": "...",
      "series_dim": "...",
      "facet_dim": "...",
      "metric_field": "...",
      "value_unit": "...",
      "labels": {
        "title": "...",
        "x": "...",
        "y": "...",
        "legend": "..."
      }
    }

    Boleh datang dalam bentuk:
    - JSON langsung
    - atau dibungkus ```json ... ```
    """
    text = raw_text.strip()
    if text.startswith("```"):
        # Buang ```json / ``` dan penutupnya
        text = text.lstrip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()
        if text.endswith("```"):
            text = text[:-3].strip()

    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError(f"Tidak ditemukan objek JSON valid dalam respons LLM: {text!r}")

    json_str = text[start : end + 1]
    data = json.loads(json_str)
    if not isinstance(data, dict):
        raise ValueError("Output LLM untuk ChartIntent bukan object JSON.")

    return data


# ---------------------------------------------------------------------------
# Util: validasi ringan + merge dengan base_chart_intent
# ---------------------------------------------------------------------------

_ALLOWED_CHART_TYPES = {
    "line",
    "bar",
    "grouped_bar",
    "stacked_bar",
    "histogram",
}

_ALLOWED_DIMS = {None, "year", "region", "jenis", "measure"}


def _merge_chart_intent(
    base: ChartIntent,
    proposed: Dict[str, Any],
) -> ChartIntent:
    """
    Merge ChartIntent hasil LLM dengan base_chart_intent:

    - chart_type       → must be in _ALLOWED_CHART_TYPES
    - primary_dim      → must be in _ALLOWED_DIMS
    - series_dim       → must be in _ALLOWED_DIMS
    - facet_dim        → must be in _ALLOWED_DIMS
    - metric_field     → kalau tidak disebut, tetap pakai base.metric_field
    - value_unit       → TIDAK BOLEH diubah (pakai base)
    - labels.*         → boleh override kalau string; kalau tidak, tetap base
    """
    merged: ChartIntent = dict(base)

    # chart_type
    ct = proposed.get("chart_type")
    if isinstance(ct, str) and ct in _ALLOWED_CHART_TYPES:
        merged["chart_type"] = ct

    # dims
    for key in ("primary_dim", "series_dim", "facet_dim"):
        val = proposed.get(key)
        if val is None or val in _ALLOWED_DIMS:
            merged[key] = val

    # metric_field: kalau explicit dan string, boleh override
    mf = proposed.get("metric_field")
    if isinstance(mf, str) and mf:
        merged["metric_field"] = mf

    # value_unit: sengaja TIDAK diubah (kita percayakan ke operations engine)
    # → abaikan proposed["value_unit"]

    # labels
    base_labels = dict(base.get("labels") or {})
    proposed_labels = proposed.get("labels") or {}
    if isinstance(proposed_labels, dict):
        for k in ("title", "x", "y", "legend"):
            v = proposed_labels.get(k)
            if isinstance(v, str) and v.strip():
                base_labels[k] = v.strip()
    merged["labels"] = base_labels

    return merged


# ---------------------------------------------------------------------------
# Kelas utama LLM enricher
# ---------------------------------------------------------------------------

class ChartIntentLLMEnricher:
    """
    Pembungkus LLM untuk memperkaya ChartIntent.

    Cara pakai (terhubung ke hook):

      from .chart_intent_llm import ChartIntentLLMEnricher
      enricher = ChartIntentLLMEnricher(model_name="gemini-2.5-flash-lite")

      final_chart_intent = enrich_chart_intent_with_llm(
          selection=selection,
          dataset=analytic_dataset_after_ops,
          base_chart_intent=base_chart_intent,
          llm_enricher=enricher.enrich,
      )
    """

    def __init__(self, model_name: str = "gemini-2.5-flash-lite") -> None:
        load_dotenv()
        api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError(
                "GOOGLE_API_KEY atau GEMINI_API_KEY tidak ditemukan di environment/.env."
            )
        self.client = genai.Client(api_key=api_key)
        self.model_name = model_name
        self.context_md = _load_chart_intent_context_md()

    # ------------------------------------------------------------------
    # Prompt builder
    # ------------------------------------------------------------------

    def _build_prompt(
        self,
        selection: Dict[str, Any],
        analytic_schema_summary: Dict[str, Any],
        base_chart_intent: ChartIntent,
    ) -> str:
        """
        Menyusun prompt LLM:

        Input ke LLM:
        - context_md (instruksi peran)
        - selection ringkas (query_normalized, operations, time, regions)
        - analytic_schema_summary (dims + metric)
        - base_chart_intent (hasil rule-based)
        Output yang diminta:
        - ChartIntent baru dalam format JSON ketat.
        """
        selection_for_llm = {
            "query_original": selection.get("query_original") or selection.get("query"),
            "query_normalized": selection.get("query_normalized"),
            "operations": selection.get("operations"),
            "time": selection.get("time"),
            "regions": selection.get("regions"),
            "constraints": selection.get("constraints"),
        }

        payload = {
            "selection": selection_for_llm,
            "analytic_schema_summary": analytic_schema_summary,
            "base_chart_intent": base_chart_intent,
        }

        payload_json = json.dumps(payload, ensure_ascii=False, indent=2)

        # Instruksi output JSON
        schema_hint = """
FORMAT KELUARAN (HARUS JSON SAJA, TANPA TEKS DI LUAR OBJEK):

{
  "chart_type": "line | bar | grouped_bar | stacked_bar | histogram",
  "primary_dim": "year | region | jenis | measure | null",
  "series_dim": "year | region | jenis | measure | null",
  "facet_dim": "year | region | jenis | measure | null",
  "metric_field": "nama field metric yang dipakai (misalnya 'value' atau 'share_of_total')",
  "value_unit": "nilai unit Y AXIS SEKARANG (tetap isi sama dengan base_chart_intent.value_unit)",
  "labels": {
    "title": "judul manusiawi",
    "x": "label sumbu X",
    "y": "label sumbu Y",
    "legend": "label legend (kalau ada)"
  }
}
"""

        prompt = f"""
{self.context_md}

==============================
INPUT UNTUK ANDA
==============================

Berikut ini ringkasan pilihan pengguna, struktur dataset analitik, dan rencana chart rule-based:

{payload_json}

{schema_hint}

INGAT BATASAN:
- Anda HANYA boleh memilih ulang chart_type, primary_dim, series_dim, facet_dim,
  dan memperbaiki labels (title/x/y/legend).
- Anda TIDAK BOLEH:
  * menciptakan dimensi baru di luar year/region/jenis/measure,
  * menunjuk metric_field yang tidak ada di dataset,
  * mengubah value_unit (isi saja sama dengan base_chart_intent.value_unit),
  * membuat struktur JSON lain di luar skema di atas.

KIRIM HANYA SATU OBJEK JSON SESUAI SKEMA.
"""
        return prompt

    # ------------------------------------------------------------------
    # Public API: callable untuk hook
    # ------------------------------------------------------------------

    def enrich(
        self,
        selection: Dict[str, Any],
        analytic_schema_summary: Dict[str, Any],
        base_chart_intent: ChartIntent,
    ) -> ChartIntent:
        """
        Fungsi yang sesuai dengan kontrak llm_enricher di enrich_chart_intent_with_llm:

        - Input:
            selection, analytic_schema_summary, base_chart_intent
        - Output:
            ChartIntent (bisa sama dengan base atau sudah diperkaya).
        """
        prompt = self._build_prompt(
            selection=selection,
            analytic_schema_summary=analytic_schema_summary,
            base_chart_intent=base_chart_intent,
        )

        resp = self.client.models.generate_content(
            model=self.model_name,
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.4,
                top_p=0.9,
                top_k=32,
            ),
        )

        raw_text = getattr(resp, "text", None)
        if not raw_text:
            # fallback ekstrak manual dari candidates
            parts = []
            try:
                for p in resp.candidates[0].content.parts:
                    if hasattr(p, "text") and p.text:
                        parts.append(p.text)
                raw_text = "\n".join(parts).strip()
            except Exception as e:
                raise RuntimeError(f"Tidak dapat mengekstrak teks dari respons LLM chart intent: {e}")

        try:
            proposed = _extract_chart_intent_json(raw_text)
        except Exception:
            # Gagal parsing → balik ke base apa adanya
            return base_chart_intent

        # Merge + validasi ringan
        final_intent = _merge_chart_intent(base_chart_intent, proposed)
        return final_intent


__all__ = ["ChartIntentLLMEnricher"]
