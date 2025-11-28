# ./backend/vega/operations_engine.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Semantic Layer #2 – Operations Engine (pure Python, no LLM)
#
# Fungsi:
# - Menerima:
#     * intent / selection (JSON)
#     * AnalyticDataset (hasil build_analytic_dataset)
#     * analytic_op_plan (hasil analytic_op_planner_llm.plan_analytic_operations)
# - Menjalankan langkah-langkah operasi deterministik (filter, groupby, share, top-N, growth, dsb.)
#   DI ATAS AnalyticDataset.rows (list-of-dicts).
#
# Catatan:
# - Engine ini sengaja sederhana (list/dict, tanpa pandas).
# - Beberapa operasi (mis. define_region_groups dengan pulau_in) butuh metadata tambahan.
#   Versi awal ini hanya mengimplementasikan subset yang aman → terutama berbasis dimensi canonical
#   seperti "year", "region", "jenis", "measure".
#
# Struktur AnalyticDataset (konvensi):
#
# AnalyticDataset = {
#   "grain": "year_region_jenis_measure",
#   "time_dim": "year" | None,
#   "region_dim": "region" | None,
#   "jenis_dim": "jenis" | None,
#   "measure_dim": "measure" | None,
#   "value_field": "value",
#   "meta": {...},
#   "rows": [
#     {
#       "year": 2015,
#       "region": "Provinsi Jawa Barat",
#       "jenis": "Realisasi",
#       "measure": "Belanja Pegawai",
#       "value": 123.0,
#       ...
#     },
#     ...
#   ]
# }
#
# analytic_op_plan (versi minimal):
#
# {
#   "version": 1,
#   "effective_operations": ["trend", "compare_groups"],
#   "value_unit": "idr_billion",
#   "steps": [
#     { "op": "filter_time_range", ... },
#     { "op": "aggregate", ... },
#     ...
#   ]
# }
#
# API publik:
#   apply_operations(intent, dataset, analytic_op_plan=None) -> AnalyticDataset
#
# Jika analytic_op_plan None atau tidak punya steps → dataset dikembalikan apa adanya.

from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, List, Optional, Tuple

AnalyticDataset = Dict[str, Any]
AnalyticOpPlan = Dict[str, Any]


# ----------------------------------------------------------------------
# Utilitas dasar
# ----------------------------------------------------------------------


def _clone_dataset(dataset: AnalyticDataset) -> AnalyticDataset:
    """
    Clone ringan AnalyticDataset:
    - meta dan rows di-deepcopy,
    - field lain di-copy biasa.
    """
    cloned: AnalyticDataset = {
        "grain": dataset.get("grain"),
        "time_dim": dataset.get("time_dim"),
        "region_dim": dataset.get("region_dim"),
        "jenis_dim": dataset.get("jenis_dim"),
        "measure_dim": dataset.get("measure_dim"),
        "value_field": dataset.get("value_field", "value"),
        "meta": deepcopy(dataset.get("meta", {})),
        "rows": deepcopy(dataset.get("rows", [])),
    }
    return cloned


def _get_value_field(dataset: AnalyticDataset, step: Dict[str, Any]) -> str:
    """
    Ambil nama kolom nilai yang dipakai di langkah ini:
    - jika step.value_field ada → pakai itu
    - else pakai dataset.value_field
    """
    if isinstance(step, dict) and isinstance(step.get("value_field"), str):
        return step["value_field"]
    return dataset.get("value_field", "value")


# ----------------------------------------------------------------------
# Implementasi tiap operasi
# ----------------------------------------------------------------------


def _op_filter_time_range(dataset: AnalyticDataset, step: Dict[str, Any]) -> AnalyticDataset:
    """
    {
      "op": "filter_time_range",
      "time_dim": "year",
      "from": 2011,
      "to": 2020
    }
    """
    time_dim = step.get("time_dim") or dataset.get("time_dim")
    if not time_dim:
        return dataset  # tidak ada dimensi waktu → no-op

    from_year = step.get("from")
    to_year = step.get("to")

    rows_new: List[Dict[str, Any]] = []
    for r in dataset["rows"]:
        v = r.get(time_dim)
        if v is None:
            continue
        try:
            year_val = int(v)
        except Exception:
            continue

        if from_year is not None and year_val < from_year:
            continue
        if to_year is not None and year_val > to_year:
            continue
        rows_new.append(r)

    ds = _clone_dataset(dataset)
    ds["rows"] = rows_new
    return ds


def _op_filter_dim_values(dataset: AnalyticDataset, step: Dict[str, Any]) -> AnalyticDataset:
    """
    {
      "op": "filter_dim_values",
      "dim": "jenis",
      "include": ["Realisasi"],
      "exclude": []
    }
    """
    dim = step.get("dim")
    if not dim:
        return dataset

    include = step.get("include")
    exclude = step.get("exclude")

    include_set = set(include) if isinstance(include, list) else None
    exclude_set = set(exclude) if isinstance(exclude, list) else set()

    rows_new: List[Dict[str, Any]] = []
    for r in dataset["rows"]:
        v = r.get(dim)
        # Exclude selalu menang
        if v in exclude_set:
            continue
        if include_set is not None and v not in include_set:
            continue
        rows_new.append(r)

    ds = _clone_dataset(dataset)
    ds["rows"] = rows_new
    return ds


def _match_region_group_rule(row: Dict[str, Any], rule: Dict[str, Any]) -> bool:
    """
    Helper untuk define_region_groups.

    Versi awal: HANYA dukung:
      - "region_in": [..]
      - "region_not_in": [..]

    Kunci lain seperti "pulau_in", "provinsi_in" membutuhkan metadata tambahan
    yang belum ada di AnalyticDataset versi ini → diabaikan dulu dengan aman.
    """
    region_val = row.get("region")

    region_in = rule.get("region_in")
    if isinstance(region_in, list):
        if region_val not in region_in:
            return False

    region_not_in = rule.get("region_not_in")
    if isinstance(region_not_in, list):
        if region_val in region_not_in:
            return False

    # Kunci lain seperti "pulau_in" / "provinsi_in" diabaikan untuk sementara.
    return True


def _op_define_region_groups(dataset: AnalyticDataset, step: Dict[str, Any]) -> AnalyticDataset:
    """
    {
      "op": "define_region_groups",
      "source_dim": "region",
      "new_dim": "region_group",
      "groups": [
        {
          "label": "DKI Jakarta",
          "include": { "region_in": ["Provinsi DKI Jakarta"] },
          "exclude": {}
        },
        ...
      ],
      "fallback_bucket": null | "Lainnya"
    }

    Versi awal:
    - hanya mendukung rule include/exclude berbasis nilai dimensi 'region'.
    - pulau_in / provinsi_in belum di-support (butuh mapping tambahan).
    """
    source_dim = step.get("source_dim") or dataset.get("region_dim") or "region"
    new_dim = step.get("new_dim") or "region_group"
    groups = step.get("groups") or []
    fallback_bucket = step.get("fallback_bucket")

    if not isinstance(groups, list) or not groups:
        return dataset  # tidak ada definisi grup

    rows_new: List[Dict[str, Any]] = []

    for r in dataset["rows"]:
        assigned_label: Optional[str] = None

        for g in groups:
            label = g.get("label")
            include_rule = g.get("include") or {}
            exclude_rule = g.get("exclude") or {}

            # mulai dari asumsi match terhadap include; kalau include kosong → selalu match
            include_ok = _match_region_group_rule(r, include_rule) if include_rule else True
            exclude_ok = not _match_region_group_rule(r, exclude_rule) if exclude_rule else True

            if include_ok and exclude_ok:
                assigned_label = label
                break

        if assigned_label is None:
            if fallback_bucket is None:
                # row dibuang (tidak masuk kelompok mana pun)
                continue
            assigned_label = fallback_bucket

        r2 = dict(r)
        r2[new_dim] = assigned_label
        rows_new.append(r2)

    ds = _clone_dataset(dataset)
    ds["rows"] = rows_new

    # Update metadata & grain
    ds["meta"].setdefault("derived_dims", {})
    ds["meta"]["derived_dims"][new_dim] = {
        "source_dim": source_dim,
        "origin": "define_region_groups",
    }

    # Kalau ini memang “pengganti” dimensi wilayah utama,
    # set region_dim ke new_dim supaya chart planner pakai itu.
    # Default region_dim di AnalyticDataset = "region".
    current_region_dim = dataset.get("region_dim") or "region"
    if source_dim == current_region_dim:
        ds["region_dim"] = new_dim

    # Perluas grain kalau belum ada
    grain = ds.get("grain") or ""
    parts = [p for p in grain.split("_") if p] if grain else []
    if new_dim not in parts:
        parts.append(new_dim)
        ds["grain"] = "_".join(parts)

    return ds



def _op_aggregate(dataset: AnalyticDataset, step: Dict[str, Any]) -> AnalyticDataset:
    """
    {
      "op": "aggregate",
      "group_by": ["year", "region_group", "jenis"],
      "agg": "sum",              // "sum" | "avg" | "mean" | "min" | "max" | "count"
      "value_field": "value",
      "output_field": "value"    // opsional, default = value_field
    }

    Catatan desain:
    - HANYA meng-agregasi di atas `value_field` (atau `output_field` jika disediakan).
    - Semua dimensi di luar group_by sengaja di-aggregate-away (hilang).
    - Jika ada kombinasi group_by yang tidak punya nilai numerik → kombinasi itu di-skip.
    """
    group_by = step.get("group_by") or []
    agg = (step.get("agg") or "sum").lower()
    value_field = _get_value_field(dataset, step)
    output_field = step.get("output_field") or value_field

    if not group_by:
        # Tidak ada group_by → tidak jelas mau aggregate apa → no-op
        return dataset

    supported_aggs = {"sum", "avg", "mean", "min", "max", "count"}
    if agg not in supported_aggs:
        # Untuk sekarang cuma support set di atas; selain itu → no-op aman
        print(f"[WARN] aggregate: agg='{agg}' belum didukung, dataset dikembalikan apa adanya.")
        return dataset

    rows = dataset.get("rows") or []
    if not isinstance(rows, list) or not rows:
        return dataset

    # ------------------------------------------------------------------
    # Kumpulkan nilai per key group_by
    # ------------------------------------------------------------------
    buckets: Dict[Tuple[Any, ...], List[float]] = {}

    for r in rows:
        key = tuple(r.get(dim) for dim in group_by)
        v = r.get(value_field)

        if agg == "count":
            # untuk count, kita tidak butuh nilai numerik,
            # cukup hitung jumlah baris per key.
            buckets.setdefault(key, []).append(1.0)
            continue

        if isinstance(v, (int, float)):
            buckets.setdefault(key, []).append(float(v))

    # ------------------------------------------------------------------
    # Hitung agregat per bucket
    # ------------------------------------------------------------------
    def _reduce(vals: List[float]) -> Optional[float]:
        if not vals:
            return None
        if agg == "sum":
            return sum(vals)
        if agg in ("avg", "mean"):
            return sum(vals) / len(vals)
        if agg == "min":
            return min(vals)
        if agg == "max":
            return max(vals)
        if agg == "count":
            return float(len(vals))
        return None  # fallback (harusnya tidak sampai sini)

    rows_new: List[Dict[str, Any]] = []

    for key, vals in buckets.items():
        agg_val = _reduce(vals)
        if agg_val is None:
            # tidak ada nilai valid untuk kombinasi ini → skip
            continue

        row_out: Dict[str, Any] = {}

        # isi dimensi group_by sesuai urutan
        for i, dim in enumerate(group_by):
            row_out[dim] = key[i]

        # isi nilai agregat
        row_out[output_field] = agg_val
        rows_new.append(row_out)

    # ------------------------------------------------------------------
    # Bangun dataset baru
    # ------------------------------------------------------------------
    ds = _clone_dataset(dataset)
    ds["rows"] = rows_new

    # grain baru: berdasarkan group_by
    ds["grain"] = "_".join(group_by)

    # update value_field ke output_field (supaya downstream konsisten)
    ds["value_field"] = output_field

    # metadata agregasi
    ds["meta"]["last_aggregate"] = {
        "group_by": group_by,
        "agg": agg,
        "value_field": value_field,
        "output_field": output_field,
        "rows_before": len(rows),
        "rows_after": len(rows_new),
    }

    return ds



def _op_compute_share_of_total(dataset: AnalyticDataset, step: Dict[str, Any]) -> AnalyticDataset:
    """
    {
      "op": "compute_share_of_total",
      "group_by": ["year"],
      "dim": "region",
      "value_field": "value",
      "share_field": "share_of_total",
      "as_percent": true
    }

    Logika:
    - Untuk setiap kombinasi group_by:
      * total = SUM(value_field) di semua dim
      * share = value / total
    """
    group_by = step.get("group_by") or []
    dim = step.get("dim")
    value_field = _get_value_field(dataset, step)
    share_field = step.get("share_field") or "share_of_total"
    as_percent = bool(step.get("as_percent", True))

    if not dim:
        return dataset

    rows = dataset["rows"]
    if not rows:
        return dataset

    # Hitung total per group
    totals: Dict[Tuple[Any, ...], float] = {}
    for r in rows:
        key = tuple(r.get(d) for d in group_by)
        v = r.get(value_field)
        if isinstance(v, (int, float)):
            totals[key] = totals.get(key, 0.0) + float(v)

    rows_new: List[Dict[str, Any]] = []
    for r in rows:
        key = tuple(r.get(d) for d in group_by)
        total = totals.get(key)
        if not total or total == 0:
            # Tidak bisa hitung share → skip atau share=0
            continue
        v = r.get(value_field)
        if not isinstance(v, (int, float)):
            continue

        share = float(v) / float(total)
        if as_percent:
            share *= 100.0

        r2 = dict(r)
        r2[share_field] = share
        rows_new.append(r2)

    ds = _clone_dataset(dataset)
    ds["rows"] = rows_new
    ds["value_field"] = share_field
    ds["meta"]["value_unit"] = "percent" if as_percent else ds["meta"].get("value_unit", "unitless")
    ds["meta"]["share_info"] = {
        "group_by": group_by,
        "dim": dim,
        "value_field": value_field,
        "share_field": share_field,
        "as_percent": as_percent,
    }

    return ds


def _op_top_n_by_dim(dataset: AnalyticDataset, step: Dict[str, Any]) -> AnalyticDataset:
    """
    {
      "op": "top_n_by_dim",
      "dim": "region",
      "n": 5,
      "value_field": "value",
      "include_others_bucket": true,
      "others_label": "Lainnya"
    }

    Versi awal:
    - HANYA menerapkan filter ke N dimensi teratas (by total value).
    - "others" bucket belum diimplementasi (dibuat metadata saja).
    """
    dim = step.get("dim")
    n = step.get("n")
    value_field = _get_value_field(dataset, step)

    if not dim or not isinstance(n, int) or n <= 0:
        return dataset

    rows = dataset["rows"]
    if not rows:
        return dataset

    totals: Dict[Any, float] = {}
    for r in rows:
        key = r.get(dim)
        if key is None:
            continue
        v = r.get(value_field)
        if isinstance(v, (int, float)):
            totals[key] = totals.get(key, 0.0) + float(v)

    # Urutkan dimensi berdasarkan total (desc)
    ordered = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
    top_keys = {k for k, _ in ordered[:n]}

    rows_new: List[Dict[str, Any]] = [r for r in rows if r.get(dim) in top_keys]

    ds = _clone_dataset(dataset)
    ds["rows"] = rows_new
    ds["meta"]["top_n"] = {
        "dim": dim,
        "n": n,
        "value_field": value_field,
        "selected_values": list(top_keys),
        "others_bucket_implemented": False,
    }

    return ds


def _op_compute_growth_over_time(dataset: AnalyticDataset, step: Dict[str, Any]) -> AnalyticDataset:
    """
    {
      "op": "compute_growth_over_time",
      "time_dim": "year",
      "partition_by": ["region", "measure", "jenis"],
      "value_field": "value",
      "growth_field": "growth_pct",
      "mode": "pct"   // atau "abs"
    }

    Versi awal:
    - Menghitung growth relatif antar tahun dalam setiap partition.
    - Baris pertama per partition → growth = None (tidak ada tahun sebelumnya).
    """
    time_dim = step.get("time_dim") or dataset.get("time_dim")
    partition_by = step.get("partition_by") or []
    value_field = _get_value_field(dataset, step)
    growth_field = step.get("growth_field") or "growth"
    mode = step.get("mode", "pct")

    if not time_dim:
        return dataset

    rows = dataset["rows"]
    if not rows:
        return dataset

    # Group rows per partition
    partitions: Dict[Tuple[Any, ...], List[Dict[str, Any]]] = {}
    for r in rows:
        key = tuple(r.get(d) for d in partition_by)
        partitions.setdefault(key, []).append(r)

    rows_new: List[Dict[str, Any]] = []

    for key, part_rows in partitions.items():
        # sort by time_dim
        try:
            part_rows_sorted = sorted(part_rows, key=lambda r: (r.get(time_dim) is None, r.get(time_dim)))
        except Exception:
            part_rows_sorted = part_rows

        prev_value: Optional[float] = None

        for r in part_rows_sorted:
            v = r.get(value_field)
            v_float: Optional[float] = float(v) if isinstance(v, (int, float)) else None

            r2 = dict(r)

            if prev_value is None or v_float is None:
                r2[growth_field] = None
            else:
                if mode == "pct":
                    if prev_value == 0:
                        r2[growth_field] = None
                    else:
                        r2[growth_field] = (v_float - prev_value) / prev_value * 100.0
                else:  # "abs" atau lainnya
                    r2[growth_field] = v_float - prev_value

            if v_float is not None:
                prev_value = v_float

            rows_new.append(r2)

    ds = _clone_dataset(dataset)
    ds["rows"] = rows_new
    ds["value_field"] = growth_field
    if mode == "pct":
        ds["meta"]["value_unit"] = "percent"
    ds["meta"]["growth_info"] = {
        "time_dim": time_dim,
        "partition_by": partition_by,
        "value_field": value_field,
        "growth_field": growth_field,
        "mode": mode,
    }

    return ds


def _op_mark_value_unit(dataset: AnalyticDataset, step: Dict[str, Any]) -> AnalyticDataset:
    """
    {
      "op": "mark_value_unit",
      "value_unit": "idr_billion",
      "scale": 1000000000.0
    }

    Versi awal:
    - HANYA menandai metadata (TIDAK mengubah nilai).
    - Transform pembagian (mis. /1e9) akan dilakukan di sisi Vega (transform.calculate).
    """
    value_unit = step.get("value_unit")
    scale = step.get("scale")

    ds = _clone_dataset(dataset)
    if value_unit:
        ds["meta"]["value_unit"] = value_unit
    if isinstance(scale, (int, float)):
        ds["meta"]["value_scale"] = float(scale)
    return ds


# ----------------------------------------------------------------------
# Dispatcher utama
# ----------------------------------------------------------------------


def _apply_single_step(dataset: AnalyticDataset, step: Dict[str, Any]) -> AnalyticDataset:
    """
    Jalankan satu step operasi di atas dataset.
    Jika op tidak dikenal atau gagal → dataset dikembalikan apa adanya.
    """
    op = step.get("op")
    if not isinstance(op, str):
        return dataset

    try:
        if op == "filter_time_range":
            return _op_filter_time_range(dataset, step)
        elif op == "filter_dim_values":
            return _op_filter_dim_values(dataset, step)
        elif op == "define_region_groups":
            return _op_define_region_groups(dataset, step)
        elif op == "aggregate":
            return _op_aggregate(dataset, step)
        elif op == "compute_share_of_total":
            return _op_compute_share_of_total(dataset, step)
        elif op == "top_n_by_dim":
            return _op_top_n_by_dim(dataset, step)
        elif op == "compute_growth_over_time":
            return _op_compute_growth_over_time(dataset, step)
        elif op == "mark_value_unit":
            return _op_mark_value_unit(dataset, step)
        else:
            # op tidak dikenal → no-op
            return dataset
    except Exception as e:
        # Supaya pipeline tidak mati total kalau satu step error.
        # Versi awal: print warning; bisa diganti logger nanti.
        print(f"[WARN] Gagal menjalankan operasi '{op}': {e}")
        return dataset


def apply_operations(
    intent: Dict[str, Any],
    dataset: AnalyticDataset,
    analytic_op_plan: Optional[AnalyticOpPlan] = None,
) -> AnalyticDataset:
    """
    API publik untuk Semantic Layer #2.

    Parameter:
    - intent           : JSON intent/selection (dipakai hanya untuk metadata/log)
    - dataset          : AnalyticDataset dari build_analytic_dataset
    - analytic_op_plan : hasil plan_analytic_operations(selection, analytic_schema_summary)

    Perilaku:
    - Jika analytic_op_plan None atau tidak punya "steps" → kembalikan dataset apa adanya.
    - Jika ada steps → jalankan satu per satu secara berurutan.
    - Di akhir, jika analytic_op_plan.value_unit ada → update meta.value_unit.
    """
    if not isinstance(dataset, dict):
        raise ValueError("dataset pada apply_operations harus berupa dict AnalyticDataset.")

    if not analytic_op_plan or not isinstance(analytic_op_plan, dict):
        # Tidak ada rencana operasi → identitas
        return dataset

    steps = analytic_op_plan.get("steps")
    if not isinstance(steps, list) or not steps:
        return dataset

    current = _clone_dataset(dataset)

    for step in steps:
        if not isinstance(step, dict):
            continue
        current = _apply_single_step(current, step)

    # Sinkronkan value_unit dari plan (jika ada)
    plan_value_unit = analytic_op_plan.get("value_unit")
    if plan_value_unit:
        current["meta"]["value_unit"] = plan_value_unit

    # Simpan metadata ringkas tentang plan
    current["meta"]["analytic_op_plan"] = {
        "effective_operations": analytic_op_plan.get("effective_operations"),
        "value_unit": analytic_op_plan.get("value_unit"),
    }
    # Bisa juga simpan query_original untuk jejak
    if isinstance(intent, dict):
        current["meta"].setdefault("selection_summary", {})
        current["meta"]["selection_summary"].setdefault(
            "query_original", intent.get("query_original") or intent.get("query")
        )

    return current


__all__ = ["apply_operations"]
