# ./backend/vega/narrative_llm.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Narasi & Insight LLM – Vega side
#
# Fungsi:
# - Satu-satunya tempat LLM dipakai di sisi Vega.
# - Mengambil:
#     * intent (selection / intent JSON),
#     * chart_intent (hasil plan_chart),
#     * summary_stats (ringkasan dataset),
#   lalu menghasilkan:
#     {
#       "narrative": "teks 2–4 kalimat...",
#       "insights": ["...", "...", ...]
#     }
#
# Konteks dan instruksi detail untuk LLM disimpan di:
#   ./backend/external_knowledge/vega_schema_planner_context.md
#
# Contoh Vega-Lite spec (untuk referensi pola chart, bukan data) diambil dari:
#   ./backend/vega/samples/*.json

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List

from dotenv import load_dotenv
from google import genai
from google.genai import types


def _load_narrative_context_md() -> str:
    """
    Membaca dokumen konteks LLM untuk narasi & insight dari:
      ./backend/external_knowledge/vega_schema_planner_context.md
    (relatif ke ./backend)
    """
    this_file = Path(__file__).resolve()
    backend_dir = this_file.parent.parent
    ctx_path = backend_dir / "external_knowledge" / "vega_schema_planner_context.md"

    if not ctx_path.exists():
        raise FileNotFoundError(
            f"Context MD untuk narrative LLM tidak ditemukan: {ctx_path}"
        )

    return ctx_path.read_text(encoding="utf-8")


def _load_vega_samples() -> Dict[str, Any]:
    """
    Membaca contoh Vega-Lite dari:
      ./backend/vega/samples/*.json

    Return:
      dict dengan key = nama file (tanpa .json), value = parsed JSON
    """
    this_file = Path(__file__).resolve()
    vega_dir = this_file.parent
    samples_dir = vega_dir / "samples"

    if not samples_dir.exists():
        return {}

    examples: Dict[str, Any] = {}
    for json_file in samples_dir.glob("*.json"):
        try:
            with open(json_file, "r", encoding="utf-8") as f:
                examples[json_file.stem] = json.load(f)
        except Exception as e:
            print(f"[WARN] Gagal load sample Vega-Lite {json_file.name}: {e}")
            continue
    return examples


class NarrativeGenerator:
    """
    Pembungkus pemanggilan LLM untuk narasi & insight visualisasi APBD.

    Kontrak:
      generator = NarrativeGenerator(model_name="gemini-2.5-flash-lite")
      result = generator.generate(intent, chart_intent, summary_stats)

    Output:
      {
        "narrative": str,
        "insights": [str]
      }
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
        self.context_md = _load_narrative_context_md()
        self.vega_examples = _load_vega_samples()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def generate(
        self,
        intent: Dict[str, Any],
        chart_intent: Dict[str, Any],
        summary_stats: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Menghasilkan bundle:
          { "narrative": str, "insights": [str] }

        Input:
          - intent        : JSON intent/selection (dari IntentNormalizer/AccountSelector)
          - chart_intent  : hasil plan_chart (rule-based atau versi enriched)
          - summary_stats : ringkasan dataset (build_summary_stats)
        """
        prompt = self._build_prompt(
            intent=intent,
            chart_intent=chart_intent,
            summary_stats=summary_stats,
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
            # Fallback: ekstrak manual dari candidates/parts
            parts: List[str] = []
            try:
                first_candidate = resp.candidates[0]
                for p in getattr(first_candidate, "content", {}).parts:
                    if hasattr(p, "text") and p.text:
                        parts.append(p.text)
                raw_text = "\n".join(parts).strip()
            except Exception as e:
                raise RuntimeError(
                    f"Tidak dapat mengekstrak teks narrative dari respons Gemini: {e}"
                )

        try:
            parsed = self._extract_narrative_json(raw_text)
            return parsed
        except Exception:
            # Fallback: pakai raw_text sebagai narrative polos
            return {
                "narrative": raw_text.strip(),
                "insights": [],
            }

    # ------------------------------------------------------------------
    # Prompt building
    # ------------------------------------------------------------------

    def _build_prompt(
        self,
        intent: Dict[str, Any],
        chart_intent: Dict[str, Any],
        summary_stats: Dict[str, Any],
    ) -> str:
        """
        Susun prompt untuk LLM berdasarkan:
          - context_md (instruksi peran)
          - intent ringkas
          - chart_plan (turunan chart_intent)
          - summary_stats
          - contoh Vega-Lite (samples)
        """
        # Intent singkat untuk LLM
        intent_for_llm = {
            "query_original": intent.get("query_original") or intent.get("query"),
            "query_normalized": intent.get("query_normalized"),
            "operations": intent.get("operations"),
            "time": intent.get("time"),
            "regions": intent.get("regions"),
        }

        # Map ChartIntent → chart_plan yang lebih generik
        primary_dim = chart_intent.get("primary_dim")
        metric_field = chart_intent.get("metric_field")
        group_dim = chart_intent.get("group_dim")
        facet_dim = chart_intent.get("facet_dim")

        chart_plan = {
            "chart_type": chart_intent.get("chart_type"),
            # Kompatibel dengan konteks lama (x_field/y_field/series_field/facet_field)
            "x_field": primary_dim,
            "y_field": metric_field,
            "series_field": group_dim,
            "facet_field": facet_dim,
            "value_unit": chart_intent.get("value_unit"),
            "labels": chart_intent.get("labels") or {},
        }

        payload = {
            "intent": intent_for_llm,
            "chart_plan": chart_plan,
            "summary_stats": summary_stats,
        }

        payload_json = json.dumps(payload, ensure_ascii=False, indent=2)
        examples_json = json.dumps(
            self.vega_examples, ensure_ascii=False, indent=2
        ) if self.vega_examples else "{}"

        prompt = f"""
{self.context_md}

==============================
CONTOH VEGA-LITE (REFERENSI)
==============================
Berikut adalah beberapa contoh Vega-Lite spec untuk berbagai tipe chart.
Mereka HANYA untuk referensi pola chart, BUKAN untuk diubah atau dieksekusi langsung.

{examples_json}

==============================
INPUT UNTUK ANDA
==============================

Berikut ringkasan intent pengguna, rencana chart, dan ringkasan statistik data.
Gunakan ini untuk menulis narasi dan insight.

{payload_json}

==============================
TUGAS ANDA
==============================

Berdasarkan informasi di atas:

1. Tuliskan "narrative" singkat (2–4 kalimat) dalam Bahasa Indonesia
   yang menjelaskan apa yang divisualisasikan (trend, perbandingan, pola utama).
2. Tuliskan 2–5 "insights" berupa poin observasi menarik dari data:
   - perbedaan antara wilayah,
   - tren naik/turun,
   - porsi terbesar/terkecil,
   - pola lain yang relevan.
3. Jangan buat angka spesifik yang tidak bisa didukung oleh summary_stats.
   Fokus pada pola kualitatif (misalnya "lebih besar", "cenderung naik", "dominan").

FORMAT KELUARAN (HARUS JSON SAJA, TANPA TEKS DI LUARNYA):

{{
  "narrative": "teks narasi 2–4 kalimat...",
  "insights": [
    "insight 1...",
    "insight 2...",
    "... (opsional)"
  ]
}}
"""
        return prompt

    # ------------------------------------------------------------------
    # Parsing output LLM
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_narrative_json(raw_text: str) -> Dict[str, Any]:
        """
        Parse keluaran LLM yang seharusnya JSON dengan field:
          - narrative: str
          - insights: list[str]
        Mendukung kasus di mana model mengembalikan JSON di dalam ```json ... ``` block.
        """
        text = raw_text.strip()

        # Hilangkan ```json ... ``` kalau ada
        if text.startswith("```"):
            # buang leading backticks + optional 'json'
            text = text.lstrip("`")
            if text.lower().startswith("json"):
                text = text[4:]
            text = text.strip()
            if text.endswith("```"):
                text = text[:-3].strip()

        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise ValueError(
                f"Tidak ditemukan JSON valid dalam respons LLM narrative: {text!r}"
            )

        json_str = text[start : end + 1]
        data = json.loads(json_str)

        narrative = data.get("narrative")
        if not isinstance(narrative, str):
            narrative = ""
        insights = data.get("insights")
        if not isinstance(insights, list):
            insights = []
        insights_clean = [str(x) for x in insights]

        return {
            "narrative": narrative,
            "insights": insights_clean,
        }


__all__ = ["NarrativeGenerator"]
