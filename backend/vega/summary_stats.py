# ./backend/vega/summary_stats.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Semantic Layer – Ringkasan schema & statistik
#
# Fungsi:
# - build_analytic_schema_summary(dataset)
#     → ringkasan struktur AnalyticDataset (dimensi, cardinality, dsb.)
#       untuk bahan ANALYTIC_OP_PLANNER_LLM
# - build_summary_stats(dataset, chart_intent)
#     → ringkasan ringan untuk narasi LLM (mirip versi sebelumnya, tapi
#       berbasis AnalyticDataset + ChartIntent)

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

AnalyticDataset = Dict[str, Any]
ChartIntent = Dict[str, Any]


def _collect_dim_stats(
    rows: List[Dict[str, Any]],
    dim_name: Optional[str],
    max_values: int = 50,
) -> Dict[str, Any]:
    """
    Hitung statistik sederhana untuk satu dimensi:
    - nama dimensi canonical (mis. "year", "region", "jenis", "measure")
    - cardinality, sample values
    """
    if not dim_name:
        return {
            "name": None,
            "cardinality": 0,
            "values": [],
        }

    values_set = set()
    for r in rows:
        v = r.get(dim_name)
        if v is not None:
            values_set.add(v)
            if len(values_set) >= max_values:
                break

    values = sorted(values_set)
    return {
        "name": dim_name,
        "cardinality": len(values_set),
        "values": values[:max_values],
    }


def _compute_metric_stats(
    rows: List[Dict[str, Any]],
    value_field: str,
) -> Dict[str, Any]:
    """
    Hitung ringkasan metrik numerik utama:
    - min, max, count_non_null
    """
    if not value_field:
        return {
            "name": None,
            "unit": None,
            "min": None,
            "max": None,
            "count_non_null": 0,
        }

    vals: List[float] = []
    for r in rows:
        v = r.get(value_field)
        if isinstance(v, (int, float)):
            vals.append(float(v))

    if not vals:
        return {
            "name": value_field,
            "unit": None,
            "min": None,
            "max": None,
            "count_non_null": 0,
        }

    return {
        "name": value_field,
        "unit": None,  # diisi lebih spesifik dari dataset["meta"]["value_unit"] kalau mau
        "min": min(vals),
        "max": max(vals),
        "count_non_null": len(vals),
    }


def build_analytic_schema_summary(dataset: AnalyticDataset) -> Dict[str, Any]:
    """
    Ringkasan schema AnalyticDataset untuk ANALYTIC_OP_PLANNER_LLM.

    Input:
      - dataset: AnalyticDataset dari build_analytic_dataset

    Output contoh:

      {
        "grain": "year_region_jenis_measure",
        "row_count": 1234,
        "dims": {
          "time":   {"name": "year",   "cardinality": 10, "values": [2011, ..., 2020]},
          "region": {"name": "region", "cardinality": 6,  "values": ["Prov. Jawa Barat", ...]},
          "jenis":  {"name": "jenis",  "cardinality": 2,  "values": ["Anggaran","Realisasi"]},
          "measure":{"name": "measure","cardinality": 3,  "values": ["Belanja Pegawai", ...]},
        },
        "metric": {
          "name": "value",
          "unit": "idr_raw" | "idr_billion" | "percent" | None,
          "min": ...,
          "max": ...,
          "count_non_null": ...
        },
        "flags": {
          "has_time": true/false,
          "has_region": true/false,
          "has_multi_jenis": true/false,
          "has_multi_measure": true/false,
        },
        "meta": {
          "value_unit": "idr_raw",
          "selection_summary": {...},
          "source_query_key": "0",
        }
      }
    """
    rows: List[Dict[str, Any]] = dataset.get("rows") or []
    meta: Dict[str, Any] = dataset.get("meta") or {}

    time_dim = dataset.get("time_dim")  # canonical name, mis. "year"
    region_dim = dataset.get("region_dim")  # "region"
    jenis_dim = dataset.get("jenis_dim")  # "jenis"
    measure_dim = dataset.get("measure_dim")  # "measure"
    value_field = dataset.get("value_field") or "value"

    time_stats = _collect_dim_stats(rows, time_dim)
    region_stats = _collect_dim_stats(rows, region_dim)
    jenis_stats = _collect_dim_stats(rows, jenis_dim)
    measure_stats = _collect_dim_stats(rows, measure_dim)

    metric_stats = _compute_metric_stats(rows, value_field)
    metric_stats["unit"] = meta.get("value_unit")

    # flags berdasarkan cardinality
    has_time = bool(time_stats["name"])
    has_region = bool(region_stats["name"])
    has_multi_jenis = bool(jenis_stats["name"]) and jenis_stats["cardinality"] > 1
    has_multi_measure = bool(measure_stats["name"]) and measure_stats["cardinality"] > 1

    # meta ringkas yang relevan untuk LLM
    schema_meta = {
        "value_unit": meta.get("value_unit"),
        "source_query_key": meta.get("source_query_key"),
        "row_count_before_agg": meta.get("row_count_before_agg"),
        "row_count_after_agg": meta.get("row_count_after_agg"),
        "selection_summary": meta.get("selection_summary"),
    }

    summary: Dict[str, Any] = {
        "grain": dataset.get("grain"),
        "row_count": len(rows),
        "dims": {
            "time": time_stats,
            "region": region_stats,
            "jenis": jenis_stats,
            "measure": measure_stats,
        },
        "metric": metric_stats,
        "flags": {
            "has_time": has_time,
            "has_region": has_region,
            "has_multi_jenis": has_multi_jenis,
            "has_multi_measure": has_multi_measure,
        },
        "meta": schema_meta,
    }

    return summary


def build_summary_stats(
    dataset: AnalyticDataset,
    chart_intent: ChartIntent,
) -> Dict[str, Any]:
    """
    Ringkasan ringan untuk generator narasi LLM.

    Berbeda dengan build_analytic_schema_summary yang lebih "global",
    di sini summary dikaitkan dengan ChartIntent (chart_type, primary dim, dsb.).

    Output contoh:

      {
        "row_count": 240,
        "time_field": "year",
        "years": [2011, ..., 2020],
        "region_field": "region",
        "regions": ["Provinsi DKI Jakarta", "Provinsi Jawa Tengah", ...],
        "metric_field": "value",
        "metric_min": 1.23,
        "metric_max": 456.78,
        "grain": "year_region_jenis_measure"
      }
    """
    rows: List[Dict[str, Any]] = dataset.get("rows") or []
    value_field = dataset.get("value_field") or "value"

    # Dari ChartIntent (kalau ada), kita pakai field yang dipakai di chart
    chart_type = chart_intent.get("chart_type")
    primary_dim = chart_intent.get("primary_dim")  # mis. "year" / "region" / "measure"
    group_dim = chart_intent.get("group_dim")  # mis. "region" / "jenis"
    facet_dim = chart_intent.get("facet_dim")  # opsional

    # fallback ke schema dataset kalau ChartIntent minim
    time_dim = dataset.get("time_dim") or (primary_dim if primary_dim == "year" else None)
    region_dim = dataset.get("region_dim") or (
        primary_dim if primary_dim == "region" else None
    )

    # time_field dipakai kalau chart memang temporal (line, atau operations mengandung "trend")
    operations = (chart_intent.get("operations") or []) + (
        (dataset.get("meta") or {}).get("selection_summary", {}) or {}
    ).get("operations", []) or []

    ops_set = set(operations)
    is_trend = "trend" in ops_set or chart_type == "line"

    time_field = time_dim if is_trend and time_dim else None
    region_field = region_dim

    years: List[Any] = []
    regions: List[Any] = []
    metric_vals: List[float] = []

    for r in rows:
        if time_field and r.get(time_field) is not None:
            years.append(r[time_field])
        if region_field and r.get(region_field) is not None:
            regions.append(r[region_field])
        v = r.get(value_field)
        if isinstance(v, (int, float)):
            metric_vals.append(float(v))

    years_unique = sorted(set(years)) if years else []
    regions_unique = sorted(set(regions)) if regions else []

    metric_min = min(metric_vals) if metric_vals else None
    metric_max = max(metric_vals) if metric_vals else None

    summary: Dict[str, Any] = {
        "row_count": len(rows),
        "time_field": time_field,
        "years": years_unique[:50],
        "region_field": region_field,
        "regions": regions_unique[:50],
        "metric_field": value_field,
        "metric_min": metric_min,
        "metric_max": metric_max,
        "grain": dataset.get("grain"),
        # opsional: informatif buat LLM
        "chart_type": chart_type,
        "primary_dim": primary_dim,
        "group_dim": group_dim,
        "facet_dim": facet_dim,
        "value_unit": (dataset.get("meta") or {}).get("value_unit"),
    }

    return summary
