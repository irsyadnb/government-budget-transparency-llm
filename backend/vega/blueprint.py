# ./backend/vega/blueprint.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Semantic Layer – Vega Blueprint
#
# Fungsi:
# - Mengubah ChartIntent → "blueprint" yang hampir Vega-Lite:
#     * mark (type chart)
#     * encoding (x/y/color/facet/tooltip)
#     * transform (mis. scaling ke miliar Rupiah)
#     * title, value_unit
#
# Catatan:
# - Tidak menyentuh data (AnalyticDataset.rows); itu tugas renderer.
# - Asumsi:
#     * ChartIntent sudah konsisten (hasil _plan_chart_core / plan_chart)
#     * metric_field adalah nama kolom numerik utama di AnalyticDataset'
#     * value_unit merepresentasikan cara TAMPIL (idr_raw / idr_billion / percent / other)

from __future__ import annotations

from typing import Any, Dict, List, Optional

ChartIntent = Dict[str, Any]
ChartBlueprint = Dict[str, Any]


def _infer_dim_type(field_name: Optional[str]) -> str:
    """
    Heuristik tipe Vega-Lite untuk dimensi non-metrik:
    - kalau mengandung 'tahun' / 'year' → 'ordinal'
    - selain itu → 'nominal'
    """
    if not field_name:
        return "nominal"
    lname = field_name.lower()
    if "tahun" in lname or "year" == lname:
        return "ordinal"
    return "nominal"


def _build_mark(chart_type: str) -> Any:
    """
    Mapping chart_type → mark Vega-Lite dasar.
    """
    if chart_type == "line":
        return {"type": "line", "point": True}
    if chart_type == "area":
        return {"type": "area"}
    if chart_type in ("bar", "grouped_bar", "stacked_bar", "column"):
        return {"type": "bar"}
    if chart_type == "histogram":
        return {"type": "bar"}
    # fallback
    return {"type": "bar"}


def _resolve_dim_to_field(
    abstract_dim: Optional[str],
    meta: Dict[str, Any],
) -> Optional[str]:
    """
    Map abstract dimension name (year/region/jenis/measure) ke actual field name dari meta.
    
    Contoh:
      abstract_dim="year"   → meta.get("time_dim")   → "tahun"
      abstract_dim="region" → meta.get("region_dim") → "namapemda_std"
      abstract_dim="jenis"  → meta.get("jenis_dim")  → "jenis"
      abstract_dim="measure"→ meta.get("measure_dim")→ "label_short"
      
    Jika meta tidak memiliki dimensi tersebut (None), kembalikan None.
    Ini penting untuk kasus di mana data hanya memiliki satu nilai untuk dimensi tersebut
    (mis. hanya satu region), sehingga dimensi tersebut tidak ada di data.
    """
    if not abstract_dim:
        return None
    
    mapping = {
        "year": meta.get("time_dim"),
        "region": meta.get("region_dim"),
        "jenis": meta.get("jenis_dim"),
        "measure": meta.get("measure_dim"),
    }
    
    # Jika abstract_dim ada di mapping, kembalikan nilai mapping-nya
    # (bisa None jika dimensi tidak ada di data)
    if abstract_dim in mapping:
        return mapping[abstract_dim]
    
    # Fallback: mungkin sudah berupa nama field asli (dari rule-based planner)
    # Tapi harus cek apakah field ini benar-benar ada di data
    return abstract_dim


def build_blueprint(chart_intent: ChartIntent) -> ChartBlueprint:
    """
    Ubah ChartIntent → chart_blueprint yang nyaris Vega-Lite.

    Catatan penting:
    - HANYA pakai nama kolom yang BENAR-BENAR ada di dataset, lewat meta:
        * meta["time_dim"]
        * meta["region_dim"]
        * meta["jenis_dim"]
        * meta["measure_dim"]
    - Jangan pernah pakai label abstrak seperti "region" langsung sebagai field encoding.
    """
    chart_type: str = chart_intent.get("chart_type", "bar")
    metric_field: str = chart_intent.get("metric_field", "value")
    value_unit: str = chart_intent.get("value_unit", "idr_raw")
    labels: Dict[str, Any] = chart_intent.get("labels") or {}
    meta: Dict[str, Any] = chart_intent.get("meta") or {}

    # ------------------------------------------------------------------
    # Resolve abstract dimension names → actual field names di dataset
    # ------------------------------------------------------------------
    primary_dim_abstract = chart_intent.get("primary_dim")
    group_dim_abstract = chart_intent.get("group_dim") or chart_intent.get("series_dim")
    facet_dim_abstract = chart_intent.get("facet_dim")

    primary_dim: Optional[str] = _resolve_dim_to_field(primary_dim_abstract, meta)
    group_dim: Optional[str] = _resolve_dim_to_field(group_dim_abstract, meta)
    facet_dim: Optional[str] = _resolve_dim_to_field(facet_dim_abstract, meta)

    # Hindari facet_dim bertumpuk dengan primary/group
    if facet_dim and facet_dim in {primary_dim, group_dim}:
        facet_dim = None

    # ------------------------------------------------------------------
    # Mark
    # ------------------------------------------------------------------
    mark = _build_mark(chart_type)

    # ------------------------------------------------------------------
    # Transform (mis. scaling value → miliar Rupiah)
    # ------------------------------------------------------------------
    transforms: List[Dict[str, Any]] = []
    y_field_for_encoding = metric_field
    metric_axis_title: str

    if value_unit == "percent":
        metric_axis_title = labels.get("y") or "Persentase (%)"
        y_field_for_encoding = metric_field

    elif value_unit == "idr_billion":
        # Nilai di DB = rupiah penuh → bagi 1e9 di Vega
        scaled_field = f"{metric_field}_bil"
        transforms.append(
            {
                "calculate": f"datum['{metric_field}'] / 1000000000",
                "as": scaled_field,
            }
        )
        y_field_for_encoding = scaled_field
        metric_axis_title = labels.get("y") or "Nilai (dalam Miliar Rupiah)"

    # elif value_unit == "idr_raw" or value_unit == "idr":
    #     # Nilai di DB = rupiah penuh → bagi 1e12 untuk Triliun
    #     scaled_field = f"{metric_field}_tril"
    #     transforms.append(
    #         {
    #             "calculate": f"datum['{metric_field}'] / 1000000000000",
    #             "as": scaled_field,
    #         }
    #     )
    #     y_field_for_encoding = scaled_field
    #     metric_axis_title = labels.get("y") or "Nilai (dalam Triliun Rupiah)"

    else:
        metric_axis_title = labels.get("y") or metric_field

    # ------------------------------------------------------------------
    # Encoding
    # ------------------------------------------------------------------
    encoding: Dict[str, Any] = {}

    # X axis
    if chart_type == "histogram" and not primary_dim:
        # Histogram murni → pakai metric di sumbu-x
        encoding["x"] = {
            "field": metric_field,
            "type": "quantitative",
            "bin": True,
            "axis": {"title": labels.get("x") or metric_field},
        }
        # Y tetap jumlah frekuensi (auto oleh Vega-Lite)
    elif primary_dim:
        encoding["x"] = {
            "field": primary_dim,
            "type": _infer_dim_type(primary_dim),
            "axis": {"title": labels.get("x") or primary_dim},
        }

    # Y axis (selalu quantitative)
    encoding["y"] = {
        "field": y_field_for_encoding,
        "type": "quantitative",
        "axis": {"title": metric_axis_title},
    }

    # Color / series: wajib pakai field yang benar (region_dim / jenis_dim / measure_dim / dst.)
    if group_dim:
        encoding["color"] = {
            "field": group_dim,
            "type": _infer_dim_type(group_dim),
            "legend": {"title": labels.get("legend") or group_dim},
        }

    # Facet (kolom)
    if facet_dim:
        encoding["column"] = {
            "field": facet_dim,
            "type": _infer_dim_type(facet_dim),
            "header": {"title": labels.get("facet") or facet_dim},
        }

    # ------------------------------------------------------------------
    # Tooltip: pakai FIELD YANG SEBENARNYA ADA
    # ------------------------------------------------------------------
    tooltip_fields: List[str] = []

    for f in (primary_dim, group_dim, facet_dim, metric_field):
        if f and f not in tooltip_fields:
            tooltip_fields.append(f)

    if tooltip_fields:
        tooltip_defs: List[Dict[str, Any]] = []
        for f in tooltip_fields:
            ttype = "quantitative" if f == metric_field else _infer_dim_type(f)
            tooltip_defs.append({"field": f, "type": ttype})
        encoding["tooltip"] = tooltip_defs

    # Stacking untuk stacked_bar
    if chart_type == "stacked_bar" and "y" in encoding and "color" in encoding:
        encoding["y"]["stack"] = "normalize" if value_unit == "percent" else "zero"

    # ------------------------------------------------------------------
    # Title
    # ------------------------------------------------------------------
    chart_title: str = labels.get("title") or "Visualisasi APBD"

    blueprint: ChartBlueprint = {
        "chart_type": chart_type,
        "mark": mark,
        "encoding": encoding,
        "transform": transforms,
        "title": chart_title,
        "value_unit": value_unit,
        "metric_field": metric_field,
        # Sedikit jejak untuk debugging
        "meta": {
            "primary_dim_abstract": primary_dim_abstract,
            "group_dim_abstract": group_dim_abstract,
            "facet_dim_abstract": facet_dim_abstract,
            "primary_dim": primary_dim,
            "group_dim": group_dim,
            "facet_dim": facet_dim,
        },
    }

    return blueprint
