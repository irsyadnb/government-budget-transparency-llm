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

from typing import Any, Dict, Set, List

AnalyticDataset = Dict[str, Any]
ChartBlueprint = Dict[str, Any]
VegaSpec = Dict[str, Any]

def _collect_available_fields(dataset: Dict[str, Any], spec: Dict[str, Any]) -> Set[str]:
    """
    Kumpulkan daftar field yang sah:
    - key dari AnalyticDataset.rows
    - field turunan dari transform.as di spec
    """
    available: Set[str] = set()

    # 1) Field dari AnalyticDataset.rows
    rows = dataset.get("rows") or []
    if rows and isinstance(rows[0], dict):
        for row in rows[:20]:  # sampling saja
            if isinstance(row, dict):
                available.update(row.keys())

    # 2) Field turunan dari transform.as di spec
    transforms = spec.get("transform")
    if isinstance(transforms, dict):
        transforms = [transforms]
    if isinstance(transforms, list):
        for t in transforms:
            if not isinstance(t, dict):
                continue
            as_field = t.get("as")
            if isinstance(as_field, str):
                available.add(as_field)
            elif isinstance(as_field, (list, tuple)):
                for name in as_field:
                    if isinstance(name, str):
                        available.add(name)

    return available


def _sanitize_encoding_fields(spec: Dict[str, Any], dataset: Dict[str, Any]) -> None:
    """
    Bersihkan encoding dan tooltip dari field yang tidak ada di data/transform.

    - Kalau channel (x / y / color / column / row / size / opacity / dll.)
      mengacu ke field yang tidak tersedia → channel dihapus.
    - Tooltip list: entry yang pakai field tidak tersedia → di-drop.
    """
    encoding = spec.get("encoding")
    if not isinstance(encoding, dict):
        return

    available = _collect_available_fields(dataset, spec)

    # 1) Bersihkan channel utama
    for channel in list(encoding.keys()):
        ch_def = encoding[channel]
        if isinstance(ch_def, dict):
            field_name = ch_def.get("field")
            if field_name and field_name not in available:
                # Buang channel yang mengacu field tidak dikenal
                # Misal: column.field = "region" padahal hanya ada "region_group"
                del encoding[channel]

    # 2) Bersihkan tooltip (bisa list atau dict)
    tooltip = encoding.get("tooltip")
    if isinstance(tooltip, list):
        new_tooltip: List[Any] = []
        for item in tooltip:
            if isinstance(item, dict):
                f = item.get("field")
                if f and f not in available:
                    # skip field tooltip yang tidak ada di data
                    continue
            new_tooltip.append(item)
        if new_tooltip:
            encoding["tooltip"] = new_tooltip
        else:
            # Kalau habis semua, tooltip dihapus saja
            encoding.pop("tooltip", None)
    elif isinstance(tooltip, dict):
        f = tooltip.get("field")
        if f and f not in available:
            encoding.pop("tooltip", None)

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
    
    _sanitize_encoding_fields(spec, dataset)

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
