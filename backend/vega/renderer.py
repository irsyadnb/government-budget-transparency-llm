# ./backend/vega/renderer.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Semantic Layer – Vega Renderer
#
# Fungsi:
# - Menggabungkan chart_blueprint + AnalyticDataset' → Vega-Lite spec v5 lengkap
# - INI SATU-SATUNYA tempat data.rows dimasukkan ke `data.values`.
#
# Catatan:
# - Tidak ada LLM di sini.
# - Validasi lebih lanjut akan dilakukan oleh VegaSchemaExecutor.

from __future__ import annotations

from typing import Any, Dict, List

AnalyticDataset = Dict[str, Any]
ChartBlueprint = Dict[str, Any]
VegaSpec = Dict[str, Any]


def _extract_values(dataset: AnalyticDataset) -> List[Dict[str, Any]]:
    """
    Ambil data.values dari AnalyticDataset.

    Ekspektasi:
      dataset = {
        "rows": [ { ... }, { ... }, ... ],
        ...
      }
    """
    rows = dataset.get("rows") or []
    if not isinstance(rows, list):
        raise ValueError("AnalyticDataset['rows'] harus berupa list.")
    # Pastikan tiap elemen berupa dict
    out: List[Dict[str, Any]] = []
    for r in rows:
        if isinstance(r, dict):
            out.append(r)
        else:
            # abaikan yang bukan dict (harusnya tidak terjadi)
            continue
    return out


def render_spec(chart_blueprint: ChartBlueprint, dataset: AnalyticDataset) -> VegaSpec:
    """
    Bangun Vega-Lite v5 spec dari chart_blueprint + AnalyticDataset'.

    Input:
      - chart_blueprint:
        {
          "chart_type": ...,
          "mark": {...},
          "encoding": {...},
          "transform": [...],
          "title": "...",
          "value_unit": "...",
          "metric_field": "value",
        }

      - dataset (AnalyticDataset'):
        {
          "rows": [ { "year": ..., "region": ..., "value": ..., ... }, ... ],
          "meta": {...},
          ...
        }

    Output:
      - Vega-Lite spec v5 yang siap diverifikasi oleh VegaSchemaExecutor:
        {
          "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
          "description": "...",
          "data": { "values": [...] },
          "mark": {...},
          "encoding": {...},
          "transform": [...],
          "title": "...",
          "width": "container",
          "height": 400,
          "config": {...},
        }
    """
    if not isinstance(chart_blueprint, dict):
        raise ValueError("chart_blueprint harus berupa dict.")
    if not isinstance(dataset, dict):
        raise ValueError("dataset harus berupa dict.")

    values = _extract_values(dataset)

    mark = chart_blueprint.get("mark") or {"type": "bar"}
    encoding = chart_blueprint.get("encoding") or {}
    transforms = chart_blueprint.get("transform") or []
    title = chart_blueprint.get("title") or "Visualisasi APBD"
    chart_type = chart_blueprint.get("chart_type", "bar")

    # Deskripsi generik; kalau mau nanti bisa diperkaya di layer lain
    description = f"Visualisasi data APBD (chart_type={chart_type})."

    spec: VegaSpec = {
        "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
        "description": description,
        "data": {"values": values},
        "mark": mark,
        "encoding": encoding,
        "title": title,
        "width": "container",
        "height": 400,
    }

    if transforms:
        spec["transform"] = transforms

    # Config default yang cukup aman
    spec["config"] = {
        "axis": {
            "labelFontSize": 11,
            "titleFontSize": 12,
        },
        "legend": {
            "labelFontSize": 11,
            "titleFontSize": 12,
        },
    }

    return spec
