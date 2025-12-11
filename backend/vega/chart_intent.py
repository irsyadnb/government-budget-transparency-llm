# ./backend/vega/chart_intent.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Semantic Layer – Chart Intent Planner (tanpa LLM, siap di-dekorasi LLM)
#
# Fungsi:
# - Membaca selection (intent) + AnalyticDataset'
# - Memutuskan bentuk visual dasar:
#     * chart_type  : line / bar / grouped_bar / stacked_bar / histogram
#     * primary_dim : dimensi utama di sumbu-x
#     * group_dim   : dimensi yang dijadikan warna/series (opsional)
#     * facet_dim   : dimensi yang dijadikan facet/kolom (opsional)
#     * metric_field: nama kolom nilai (value/share/growth, dsb.)
#     * value_unit  : idr_raw / idr_billion / percent / dll.
#     * labels      : title/x/y/legend/facet (generik tapi cukup layak)
#
# - TIDAK memanggil LLM.
# - Disiapkan hook untuk dekorasi LLM (enrich_chart_intent_with_llm)
#   jika suatu saat ingin label/strategi chart lebih pintar.

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set


AnalyticDataset = Dict[str, Any]
ChartIntent = Dict[str, Any]


# ---------------------------------------------------------------------------
# Helper kecil: baca dimensi / cardinality / nilai unik
# ---------------------------------------------------------------------------

def _get_dim_name(dataset: AnalyticDataset, key: str) -> Optional[str]:
    """
    Ambil nama dimensi canonical dari AnalyticDataset.
    Contoh:
      dataset["time_dim"]   → "year" atau None
      dataset["region_dim"] → "region" atau None
    """
    return dataset.get(key)


def _dim_values(dataset: AnalyticDataset, dim: str) -> List[Any]:
    rows = dataset.get("rows") or []
    vals: Set[Any] = set()
    for r in rows:
        if dim in r and r[dim] is not None:
            vals.add(r[dim])
    return list(vals)

def _dim_cardinality(dataset, dim_name: str) -> int:
    if not dim_name:
        return 0
    vals = {r.get(dim_name) for r in dataset.get("rows", [])}
    return len([v for v in vals if v is not None])

def _distinct_jenis(dataset: AnalyticDataset) -> List[Any]:
    if dataset.get("jenis_dim") != "jenis":
        return []
    return _dim_values(dataset, "jenis")


def _distinct_measures(dataset: AnalyticDataset) -> List[Any]:
    if dataset.get("measure_dim") != "measure":
        return []
    return _dim_values(dataset, "measure")


# ---------------------------------------------------------------------------
# Label heuristik
# ---------------------------------------------------------------------------

def _label_for_dim(dim: Optional[str], selection: Dict[str, Any]) -> str:
    if dim is None:
        return ""

    if dim == "year":
        return "Tahun"

    if dim == "region":
        regions = selection.get("regions") or {}
        level = regions.get("level")
        if level == "pulau":
            return "Pulau"
        if level == "provinsi":
            return "Provinsi"
        if level in {"kabkota", "kabupaten_kota", "kabupaten", "kota"}:
            return "Kabupaten/Kota"
        return "Wilayah"

    if dim == "jenis":
        return "Jenis (Anggaran/Realisasi)"

    if dim == "measure":
        return "Jenis Akun / Measure"

    return dim


def _label_for_value(value_unit: str) -> str:
    lu = (value_unit or "").lower()

    if lu in {"percent", "percentage"}:
        return "Persentase (%)"

    if lu in {"idr_billion", "rp_miliar", "rupiah_miliar"}:
        return "Nilai (dalam Miliar Rupiah)"

    if lu in {"idr_million", "rp_juta", "rupiah_juta"}:
        return "Nilai (dalam Juta Rupiah)"

    if lu in {"ratio", "index"}:
        return "Indeks / Rasio"

    return "Nilai"


def _build_generic_title(selection: Dict[str, Any], operations: List[str]) -> str:
    parts: List[str] = []
    ops_set = set(operations)

    if "trend" in ops_set:
        parts.append("Tren")
    if "compare_groups" in ops_set or "compare_regions" in ops_set:
        parts.append("Perbandingan wilayah")
    if "share" in ops_set:
        parts.append("Porsi / komposisi")
    if "top_n" in ops_set:
        parts.append("Top-N")
    if "distribution" in ops_set:
        parts.append("Distribusi")

    if not parts:
        parts.append("Visualisasi APBD")

    # Tambah sedikit konteks waktu/wilayah kalau ada (tanpa terlalu spesifik)
    time = selection.get("time") or {}
    years = []
    if isinstance(time.get("from_year"), int):
        years.append(time["from_year"])
    if isinstance(time.get("to_year"), int) and time["to_year"] != time.get("from_year"):
        years.append(time["to_year"])
    if not years and time.get("raw"):
        # Ada raw string, tapi tidak kita otak-atik, cukup hint saja
        pass

    title = " - ".join(parts)

    # Kalau ada min/max tahun yang jelas, tambahkan "YYYY–YYYY"
    if len(years) == 1:
        title += f" ({years[0]})"
    elif len(years) == 2:
        start, end = min(years), max(years)
        title += f" ({start}–{end})"

    return title


# ---------------------------------------------------------------------------
# Core rule-based planner
# ---------------------------------------------------------------------------

@dataclass
class _ChartContext:
    time_dim: Optional[str]
    region_dim: Optional[str]
    jenis_dim: Optional[str]
    measure_dim: Optional[str]
    value_field: str
    value_unit: str
    n_years: int
    n_regions: int
    n_jenis: int
    n_measures: int
    operations: List[str]


def _build_chart_context(selection: Dict[str, Any], dataset: AnalyticDataset) -> _ChartContext:
    time_dim = _get_dim_name(dataset, "time_dim")
    region_dim = _get_dim_name(dataset, "region_dim")
    jenis_dim = _get_dim_name(dataset, "jenis_dim")
    measure_dim = _get_dim_name(dataset, "measure_dim")

    value_field = dataset.get("value_field") or "value"
    meta = dataset.get("meta") or {}
    value_unit = meta.get("value_unit", "idr_raw")

    n_years = _dim_cardinality(dataset, time_dim)
    n_regions = _dim_cardinality(dataset, region_dim)
    n_jenis = len(_distinct_jenis(dataset))
    n_measures = len(_distinct_measures(dataset))

    # Jika cardinality == 0, dimensi tersebut tidak ada di data aktual
    # Set ke None agar tidak dipakai di encoding
    if n_years == 0:
        time_dim = None
    if n_regions == 0:
        region_dim = None
    if n_jenis == 0:
        jenis_dim = None
    if n_measures == 0:
        measure_dim = None

    operations = selection.get("operations") or []

    return _ChartContext(
        time_dim=time_dim,
        region_dim=region_dim,
        jenis_dim=jenis_dim,
        measure_dim=measure_dim,
        value_field=value_field,
        value_unit=value_unit,
        n_years=n_years,
        n_regions=n_regions,
        n_jenis=n_jenis,
        n_measures=n_measures,
        operations=list(operations),
    )


def _plan_chart_core(selection: Dict[str, Any], dataset: AnalyticDataset) -> ChartIntent:
    ctx = _build_chart_context(selection, dataset)
    ops_set = set(ctx.operations)

    # ------------------------------------------------------------------
    # 1) Status dimensi & metric
    # ------------------------------------------------------------------
    metric_field = ctx.value_field
    value_unit = ctx.value_unit

    has_time = bool(ctx.time_dim and ctx.n_years > 1)
    has_region = bool(ctx.region_dim and ctx.n_regions > 1)
    has_jenis = bool(ctx.jenis_dim and ctx.n_jenis > 1)
    has_measure = bool(ctx.measure_dim and ctx.n_measures > 1)

    has_trend = "trend" in ops_set
    has_compare = ("compare_groups" in ops_set) or ("compare_regions" in ops_set)
    has_share = "share" in ops_set
    has_distribution = "distribution" in ops_set
    has_top_n = "top_n" in ops_set
    has_growth = "growth" in ops_set or "growth_pct" in ops_set

    # ------------------------------------------------------------------
    # 2) Tentukan primary_dim (sumbu-x) berbasis dimensi, bukan hanya ops
    # ------------------------------------------------------------------
    primary_dim: Optional[str] = None
    group_dim: Optional[str] = None
    facet_dim: Optional[str] = None

    # Prioritas dimensi:
    #   1) waktu kalau ada → biasanya jadi tren
    #   2) region/region_group kalau tidak ada waktu
    #   3) measure kalau keduanya tidak ada
    if has_time:
        primary_dim = ctx.time_dim
    elif has_region:
        primary_dim = ctx.region_dim
    elif has_measure:
        primary_dim = ctx.measure_dim
    else:
        # fallback: pakai dimensi apa pun yang tersedia di context
        primary_dim = ctx.region_dim or ctx.measure_dim or ctx.time_dim

    # ------------------------------------------------------------------
    # 3) Tentukan chart_type (masih heuristik tapi lebih stabil)
    # ------------------------------------------------------------------
    if has_distribution and not primary_dim:
        chart_type = "histogram"
        primary_dim = None  # histogram murni hanya pakai metric
    elif has_share:
        # share → stacked_bar by default
        chart_type = "stacked_bar"
        
        # # SPECIAL CASE: Share dengan 1 region, 1 tahun, banyak measures
        # # → Ini adalah "porsi akun" dalam satu titik data
        # # → Gunakan horizontal stacked bar atau bar chart biasa
        # if not has_time and not has_region and has_measure:
        #     # Hanya ada 1 region & 1 tahun, tapi banyak akun
        #     # Buat bar chart horizontal dengan measure di Y, value di X
        #     chart_type = "bar"
        #     primary_dim = ctx.measure_dim
        #     # group_dim akan diisi None nanti, karena tidak perlu color encoding terpisah
    elif has_trend or has_time:
        # Kalau banyak tahun → line, kalau sedikit tahun bisa grouped_bar
        if ctx.n_years >= 5:
            chart_type = "line"
        else:
            chart_type = "grouped_bar"
    elif has_top_n and has_region:
        chart_type = "bar"
        primary_dim = ctx.region_dim
    elif has_compare and has_region and has_time:
        # compare region sepanjang waktu
        if ctx.n_years >= 4 or ctx.n_regions <= 6:
            chart_type = "line"
            primary_dim = ctx.time_dim
        else:
            chart_type = "grouped_bar"
            primary_dim = ctx.time_dim
    elif has_region and metric_field:
        chart_type = "bar"
        primary_dim = ctx.region_dim
    elif metric_field and not primary_dim:
        chart_type = "histogram"
        primary_dim = None
    else:
        chart_type = "bar"

    # ------------------------------------------------------------------
    # 4) Pastikan kelompok wilayah, jenis, dan akun TIDAK tergabung
    #    → beri channel visual sendiri (color / facet)
    # ------------------------------------------------------------------

    # multi_jenis artinya ada Anggaran & Realisasi (atau lebih) → harus beda
    multi_jenis = bool(ctx.jenis_dim == "jenis" and has_jenis)

    if chart_type in {"line", "grouped_bar", "bar", "stacked_bar"}:
        # 4a. Region / region_group
        #    Kalau ada banyak region_group/region → usahakan selalu jadi series (warna)
        if has_region:
            if primary_dim == ctx.time_dim:
                # waktu di X, region di color
                group_dim = ctx.region_dim
            elif primary_dim == ctx.region_dim:
                # region di X, kalau ada waktu bisa dipindah ke facet nanti
                group_dim = None  # biarkan dulu, jenis/measure akan isi color
            else:
                # fallback: kalau primary bukan region/time, jadikan region group_dim
                group_dim = ctx.region_dim

        # 4b. Jenis (Anggaran/Realisasi) harus beda channel kalau >1
        if multi_jenis:
            if group_dim is None:
                # belum ada group_dim → jadikan warna
                group_dim = ctx.jenis_dim
            else:
                # sudah ada group_dim (misal region) → facet
                if facet_dim is None:
                    facet_dim = ctx.jenis_dim

        # 4c. Measure (akun) juga jangan disatukan kalau >1
        if has_measure:
            # Kalau value_unit = "percent" dan kita lagi lihat share,
            # biasanya measure sudah dikodekan di dim lain (mis. share antar region),
            # jadi lebih hati-hati. Tapi default: treat measure as series/facet.
            # PENTING: jangan set group_dim = measure_dim jika primary_dim sudah measure_dim
            if group_dim is None and primary_dim != ctx.measure_dim:
                group_dim = ctx.measure_dim
            elif facet_dim is None and ctx.measure_dim not in {primary_dim, group_dim}:
                facet_dim = ctx.measure_dim

        # 4d. Untuk stacked_bar (share), pastikan group_dim benar
        if chart_type == "stacked_bar":
            if group_dim is None:
                # Prioritas stack:
                #   1) measure kalau >1
                #   2) jenis kalau >1
                #   3) region kalau >1
                if has_measure:
                    group_dim = ctx.measure_dim
                elif multi_jenis:
                    group_dim = ctx.jenis_dim
                elif has_region:
                    group_dim = ctx.region_dim

    # ------------------------------------------------------------------
    # 5) Finalisasi label
    # ------------------------------------------------------------------
    x_label = _label_for_dim(primary_dim, selection) if primary_dim else ""
    y_label = _label_for_value(value_unit)
    legend_label = _label_for_dim(group_dim, selection) if group_dim else ""
    facet_label = _label_for_dim(facet_dim, selection) if facet_dim else ""

    title = _build_generic_title(selection, ctx.operations)

    chart_intent: ChartIntent = {
        "chart_type": chart_type,
        "primary_dim": primary_dim,   # biasanya jadi sumbu-x
        "group_dim": group_dim,       # biasanya jadi warna/series
        "facet_dim": facet_dim,       # biasanya jadi column/row facet
        "metric_field": metric_field,
        "value_unit": value_unit,
        "operations": ctx.operations,
        "labels": {
            "title": title,
            "x": x_label,
            "y": y_label,
            "legend": legend_label,
            "facet": facet_label,
        },
        "meta": {
            "n_years": ctx.n_years,
            "n_regions": ctx.n_regions,
            "n_jenis": ctx.n_jenis,
            "n_measures": ctx.n_measures,
            "time_dim": ctx.time_dim,
            "region_dim": ctx.region_dim,
            "jenis_dim": ctx.jenis_dim,
            "measure_dim": ctx.measure_dim,
        },
    }

    return chart_intent


# ---------------------------------------------------------------------------
# Hook opsional: dekorasi LLM (belum diimplementasi, tapi siap diisi)
# ---------------------------------------------------------------------------

def enrich_chart_intent_with_llm(
    selection: Dict[str, Any],
    dataset: AnalyticDataset,
    base_chart_intent: ChartIntent,
    llm_enricher: Optional[Any] = None,
) -> ChartIntent:
    """
    Hook opsional untuk memperkaya ChartIntent dengan LLM.

    Kontrak yang DIHARAPKAN (kalau nanti diisi):

    - Input:
        * selection          : intent/selection JSON
        * dataset            : AnalyticDataset' (setelah apply_operations)
        * base_chart_intent  : hasil _plan_chart_core (rule-based)
        * llm_enricher       : callable opsional yang menerima
                               (selection, analytic_schema_summary, base_chart_intent)
                               dan mengembalikan ChartIntent baru.

    - Output:
        * ChartIntent final (boleh sama dengan base_chart_intent jika
          LLM tidak dipakai atau gagal).

    - Batasan untuk implementasi LLM nanti:
        * BOLEH:
            - memodifikasi label (title/x/y/legend/facet),
            - memilih chart_type lain yang MASIH konsisten dengan dimensi
              dan operations (misal line ↔ grouped_bar),
            - memutuskan mana dimensi yang paling enak jadi facet vs series.
        * TIDAK BOLEH:
            - menciptakan dimensi baru yang tidak ada di dataset,
            - mengubah nama metric_field menjadi kolom yang tidak ada,
            - mengubah value_unit,
            - menghasilkan struktur yang tidak bisa dirender oleh blueprint.

    Implementasi default sekarang:
    - Jika llm_enricher tidak disediakan → langsung mengembalikan base_chart_intent.
    - Kalau disediakan → dipanggil, tapi dibungkus try/except;
      kalau error, fallback ke base_chart_intent.
    """
    if llm_enricher is None:
        return base_chart_intent

    # Contoh rangkuman schema yang bisa dipakai LLM nanti:
    analytic_schema_summary = {
        "dims": {
            "time": {
                "name": dataset.get("time_dim"),
                "cardinality": _dim_cardinality(dataset, dataset.get("time_dim")),
            },
            "region": {
                "name": dataset.get("region_dim"),
                "cardinality": _dim_cardinality(dataset, dataset.get("region_dim")),
            },
            "jenis": {
                "name": dataset.get("jenis_dim"),
                "values": _distinct_jenis(dataset),
            },
            "measure": {
                "name": dataset.get("measure_dim"),
                "values": _distinct_measures(dataset),
            },
        },
        "metric": {
            "name": dataset.get("value_field"),
            "unit": (dataset.get("meta") or {}).get("value_unit", "idr_raw"),
        },
        "operations": selection.get("operations") or [],
    }

    try:
        enriched = llm_enricher(
            selection=selection,
            analytic_schema_summary=analytic_schema_summary,
            base_chart_intent=base_chart_intent,
        )
        if not isinstance(enriched, dict):
            return base_chart_intent
        # Minimal sanity check
        if "chart_type" not in enriched or "metric_field" not in enriched:
            return base_chart_intent
        return enriched
    except Exception:
        # Fallback aman
        return base_chart_intent


# ---------------------------------------------------------------------------
# API publik yang dipakai VegaSchemaPlanner
# ---------------------------------------------------------------------------

def plan_chart(
    intent: Dict[str, Any],
    dataset: AnalyticDataset,
    use_llm: bool = False,
    llm_enricher: Optional[Any] = None,
) -> ChartIntent:
    """
    Fungsi publik:

      chart_intent = plan_chart(selection, dataset')

    - Secara default (use_llm=False):
        → full rule-based, deterministic.

    - Kalau nanti mau pakai LLM:
        → set use_llm=True dan pass llm_enricher (callable)
          yang mengikuti kontrak di enrich_chart_intent_with_llm().
    """
    base = _plan_chart_core(intent, dataset)

    if not use_llm:
        return base

    return enrich_chart_intent_with_llm(
        selection=intent,
        dataset=dataset,
        base_chart_intent=base,
        llm_enricher=llm_enricher,
    )


__all__ = ["plan_chart", "enrich_chart_intent_with_llm"]
