#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# File: ./backend/vega_schema_planner.py
#
# Versi 3 – Facade / wrapper ke modul-modul di ./backend/vega/*
#
# Fungsi:
# - Menyediakan API yang SAMA seperti versi sebelumnya:
#     class VegaSchemaPlanner:
#         def create_vega_schema(self, intent, sql_plan, execution_results) -> dict
#
#   → meskipun sekarang:
#     - sql_plan TIDAK lagi dipakai (SQL final sudah ada di execution_results)
#     - di tengah ada LLM tambahan:
#         ANALYTIC_OP_PLANNER_LLM(selection, analytic_schema_summary)
#
# - Implementasi utama dipecah ke modul:
#     ./backend/vega/build_analytic_dataset.py         → build_analytic_dataset(...)
#     ./backend/vega/operations_engine.py              → apply_operations(...)
#     ./backend/vega/chart_intent.py                   → plan_chart(...)
#     ./backend/vega/blueprint.py                      → build_blueprint(...)
#     ./backend/vega/renderer.py                       → render_spec(...)
#     ./backend/vega/summary_stats.py                  → build_summary_stats(...),
#                                                        build_analytic_schema_summary(...)
#     ./backend/vega/analytic_op_planner_llm.py        → plan_analytic_operations(...)
#     ./backend/vega/narrative_llm.py                  → NarrativeGenerator(...)
#
# Flow baru (dari sudut pandang file ini):
#
#   execution_results
#     → build_analytic_dataset(selection, execution_results)                 # Semantic Layer #1
#     → build_analytic_schema_summary(dataset)                               # ringkasan schema utk LLM
#     → op_plan = plan_analytic_operations(selection, analytic_schema_summary)   # ANALYTIC_OP_PLANNER_LLM
#     → dataset' = apply_operations(selection, dataset, op_plan)             # Semantic Layer #2
#     → chart_intent = plan_chart(selection, dataset')                       # ChartIntent (rule-based / ringan)
#     → blueprint = build_blueprint(chart_intent)                            # mendekati Vega
#     → vega_spec = render_spec(blueprint, dataset')                         # Vega-Lite final
#     → summary_stats = build_summary_stats(dataset', chart_intent)          # ringkasan data
#     → narrative_bundle = NarrativeGenerator.generate(selection, chart_intent, summary_stats)
#     → return { "vega_spec", "narrative", "insights" }
#
# Catatan penting:
# - File ini sengaja tipis: hanya glue code antar modul vega/*
# - IntentNormalizer dan SQLPlanner TIDAK diubah; wrapper ini bekerja
#   di bawah mereka, mulai dari execution_results.
# - Parameter sql_plan masih ada di signature demi kompatibilitas,
#   tapi saat ini tidak dipakai lagi.
#
# Tambahan:
# - Semua artefak penting pipeline akan di-dump ke ./temp/vega
#   dalam bentuk JSON untuk debugging:
#     * 01_analytic_dataset.json
#     * 02_analytic_schema_summary.json
#     * 03_op_plan.json
#     * 04_dataset_after_ops.json
#     * 05_chart_intent.json
#     * 06_chart_blueprint.json
#     * 07_vega_spec.json
#     * 08_summary_stats.json
#     * 09_narrative_bundle.json

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

# Type alias longgar untuk menghindari circular import / ketergantungan berat
AnalyticDataset = Dict[str, Any]
ChartIntent = Dict[str, Any]
ChartBlueprint = Dict[str, Any]
VegaSpec = Dict[str, Any]

# ---------------------------------------------------------------------------
# Utilitas debug: dump artefak pipeline ke ./temp/vega
# ---------------------------------------------------------------------------


def _dump_vega_debug(name: str, payload: Any) -> None:
    """
    Menyimpan payload ke file JSON debug.

    - Menulis ke 2 lokasi:
      1) <project_root>/temp/vega/<name>.json   (berbasis lokasi file ini)
      2) <cwd>/temp/vega/<name>.json            (berbasis working dir saat proses jalan)

    - Tidak melempar error kalau gagal; error hanya di-print ke stdout.
    """

    def _json_default(obj: Any):
        from pathlib import Path as _Path

        # Koleksi → list
        if isinstance(obj, (set, tuple)):
            return list(obj)

        # Path → string
        if isinstance(obj, _Path):
            return str(obj)

        # Optional: pandas / numpy kalau kebetulan ada
        try:
            import pandas as pd  # type: ignore

            if isinstance(obj, pd.DataFrame):
                return {
                    "__type__": "DataFrame",
                    "data": obj.to_dict(orient="records"),
                }
            if isinstance(obj, pd.Series):
                return {
                    "__type__": "Series",
                    "data": obj.to_dict(),
                }
        except Exception:
            pass

        try:
            import numpy as np  # type: ignore

            if isinstance(obj, (np.integer,)):
                return int(obj)
            if isinstance(obj, (np.floating,)):
                return float(obj)
            if isinstance(obj, (np.ndarray,)):
                return obj.tolist()
        except Exception:
            pass

        # Fallback: tetap bisa di-JSON-kan via repr
        return repr(obj)

    def _write_one(base_dir: Path) -> None:
        try:
            debug_dir = base_dir / "backend" / "temp" / "vega"
            debug_dir.mkdir(parents=True, exist_ok=True)
            path = debug_dir / f"{name}.json"
            with path.open("w", encoding="utf-8") as f:
                json.dump(
                    payload,
                    f,
                    ensure_ascii=False,
                    indent=2,
                    default=_json_default,
                )
            print(f"[VEGA DEBUG] Dumped '{name}' to {path}")
        except Exception as e:
            print(f"[WARN] Gagal dump debug Vega '{name}' ke {base_dir}: {e}")

    try:
        this_file = Path(__file__).resolve()
        project_root = this_file.parent  # .../backend/.. = root

        # 1) Relatif ke root project
        _write_one(project_root)

        # 2) Relatif ke current working directory
        _write_one(Path.cwd())

    except Exception as e:
        print(f"[WARN] Gagal inisialisasi dump debug Vega '{name}': {e}")


# Import modul-modul baru di ./backend/vega/*
try:
    from vega.build_analytic_dataset import build_analytic_dataset
    from vega.operations_engine import apply_operations
    from vega.chart_intent import plan_chart
    from vega.blueprint import build_blueprint
    from vega.renderer import render_spec
    from vega.summary_stats import (
        build_summary_stats,
        build_analytic_schema_summary,
    )
    from vega.analytic_op_planner_llm import plan_analytic_operations
    from vega.narrative_llm import NarrativeGenerator
    from vega.chart_intent_llm import ChartIntentLLMEnricher
except ImportError as e:
    # Supaya error-nya eksplisit kalau modul pendukung belum dibuat.
    raise ImportError(
        "Modul-modul di ./backend/vega/* belum lengkap. "
        "Pastikan file berikut sudah ada dan bisa di-import:\n"
        "  - vega/build_analytic_dataset.py\n"
        "  - vega/operations_engine.py\n"
        "  - vega/chart_intent.py\n"
        "  - vega/blueprint.py\n"
        "  - vega/renderer.py\n"
        "  - vega/summary_stats.py\n"
        "  - vega/analytic_op_planner_llm.py\n"
        "  - vega/narrative_llm.py\n"
        f"Detail ImportError asli: {e}"
    )


class VegaSchemaPlanner:
    """
    Facade / wrapper layer untuk pipeline Vega-Lite generasi baru.

    Kontrak eksternal (dipakai orchestrator) tetap:
      planner = VegaSchemaPlanner()
      result = planner.create_vega_schema(intent, sql_plan, execution_results)

    Di dalamnya, pipeline dipecah jadi:

      1) AnalyticDataset = build_analytic_dataset(selection, execution_results)
      2) analytic_schema_summary = build_analytic_schema_summary(AnalyticDataset)
      3) op_plan = plan_analytic_operations(selection, analytic_schema_summary)   # LLM "otak operasi"
      4) AnalyticDataset' = apply_operations(selection, AnalyticDataset, op_plan)
      5) ChartIntent = plan_chart(selection, AnalyticDataset')
      6) chart_blueprint = build_blueprint(ChartIntent)
      7) vega_spec = render_spec(chart_blueprint, AnalyticDataset')
      8) summary_stats = build_summary_stats(AnalyticDataset', ChartIntent)
      9) { narrative, insights } = NarrativeGenerator.generate(selection, ChartIntent, summary_stats)

    Semua transformasi data (groupby, sum, share, top_n, growth, dst.)
    dilakukan secara deterministik di modul-modul vega/*.
    LLM di sisi Vega dipakai di dua titik:
      - plan_analytic_operations (ops planer)
      - NarrativeGenerator (narasi & insight).
    """

    def __init__(self, model_name: str = "gemini-2.5-flash-lite") -> None:
        """
        Parameter:
        - model_name: nama model LLM untuk narasi dan analytic op planner.
        """
        self.model_name = model_name
        self._narrative_generator = NarrativeGenerator(model_name=model_name)

        # NEW: LLM enricher untuk ChartIntent
        self._chart_intent_enricher = ChartIntentLLMEnricher(model_name=model_name)

    # ------------------------------------------------------------------
    # API utama untuk orchestrator
    # ------------------------------------------------------------------

    def create_vega_schema(
        self,
        intent: Dict[str, Any],
        sql_plan: Dict[str, Any],  # tidak dipakai lagi, dipertahankan demi kompatibilitas
        execution_results: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Titik masuk utama (signature sama seperti versi sebelumnya).

        Input:
        - intent           : JSON intent/selection (output IntentNormalizer/AccountSelector)
        - sql_plan         : output SQLPlanner (TIDAK lagi dipakai di tahap ini)
        - execution_results: hasil SQLExecutor (cols + rows, error, dll.)

        Output:
        - dict:
          {
            "vega_spec": {...},  # Vega-Lite v5 spec lengkap (data.values sudah terisi)
            "narrative": str,    # narasi singkat dalam Bahasa Indonesia
            "insights": [str],   # list insight kualitatif
          }
        """
        if not execution_results:
            raise ValueError("execution_results tidak boleh kosong.")

        # Untuk kejelasan, intent di sini sebenarnya sudah mencakup selection
        # (operations, time, regions, constraints, selected_accounts, dll.)
        selection = intent

        # 1) Bentuk dataset analitik standar dari hasil SQL mentah
        analytic_dataset: AnalyticDataset = build_analytic_dataset(
            selection=selection,
            execution_results=execution_results,
        )
        _dump_vega_debug("01_analytic_dataset", analytic_dataset)

        # 2) Ringkasan schema analitik sebagai bahan LLM op planner
        analytic_schema_summary: Dict[str, Any] = build_analytic_schema_summary(
            dataset=analytic_dataset,
        )
        _dump_vega_debug("02_analytic_schema_summary", analytic_schema_summary)

        # 3) LLM "otak operasi" – rencana operasi analitik di atas AnalyticDataset
        op_plan: Dict[str, Any] = plan_analytic_operations(
            selection=selection,
            analytic_schema_summary=analytic_schema_summary,
            model_name=self.model_name,
        )
        _dump_vega_debug("03_op_plan", op_plan)

        # 4) Terapkan operasi analitik deterministik (trend/share/top_n/growth, dll.)
        # 4) Terapkan operasi analitik deterministik (trend/share/top_n/growth, dll.)
        analytic_dataset_after_ops: AnalyticDataset = apply_operations(
            intent=selection,
            dataset=analytic_dataset,
            analytic_op_plan=op_plan,
        )

        _dump_vega_debug("04_dataset_after_ops", analytic_dataset_after_ops)

        # 5) Rencanakan bentuk chart (ChartIntent) berdasarkan selection + dataset
        chart_intent: ChartIntent = plan_chart(
            intent=selection,
            dataset=analytic_dataset_after_ops,
            use_llm=True,
            llm_enricher=self._chart_intent_enricher.enrich,
        )

        _dump_vega_debug("05_chart_intent", chart_intent)

        # 6) Ubah ChartIntent → blueprint yang hampir Vega-Lite (mark, encoding, transform, title)
        chart_blueprint: ChartBlueprint = build_blueprint(
            chart_intent=chart_intent,
        )
        _dump_vega_debug("06_chart_blueprint", chart_blueprint)

        # 7) Gabungkan blueprint + data → Vega-Lite v5 spec lengkap
        vega_spec: VegaSpec = render_spec(
            chart_blueprint=chart_blueprint,
            dataset=analytic_dataset_after_ops,
        )
        _dump_vega_debug("07_vega_spec", vega_spec)

        # 8) Ringkas statistik → bahan konteks untuk narasi LLM
        summary_stats: Dict[str, Any] = build_summary_stats(
            dataset=analytic_dataset_after_ops,
            chart_intent=chart_intent,
        )
        _dump_vega_debug("08_summary_stats", summary_stats)

        # 9) Narasi & insight (LLM)
        narrative_bundle: Dict[str, Any] = self._narrative_generator.generate(
            intent=selection,
            chart_intent=chart_intent,
            summary_stats=summary_stats,
        )
        _dump_vega_debug("09_narrative_bundle", narrative_bundle)

        narrative: str = narrative_bundle.get("narrative", "") or ""
        insights = narrative_bundle.get("insights") or []

        return {
            "vega_spec": vega_spec,
            "narrative": narrative,
            "insights": insights,
        }


__all__ = ["VegaSchemaPlanner"]
