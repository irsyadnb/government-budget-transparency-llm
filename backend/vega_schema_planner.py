# ./backend/vega_schema_planner.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Fungsi baru:
# - TIDAK lagi meminta LLM menyusun Vega-Lite spec.
# - Spec Vega-Lite dibangun secara deterministik di Python:
#     * infer schema dari hasil SQL,
#     * pilih chart_type dan mapping x/y/color/facet rule-based,
#     * bangun spec Vega-Lite v5 langsung di Python.
# - LLM HANYA dipakai untuk:
#     * membuat narrative (teks penjelasan),
#     * membuat daftar insights singkat.
#
# Input utama:
#   - intent          : output IntentNormalizer
#   - sql_plan        : output SQLPlanner
#   - execution_results: output sql_executor.execute / execute_with_llm_repair
#
# Output utama:
#   {
#     "vega_spec": {...},  # Vega-Lite v5 spec lengkap + data.values
#     "narrative": str,
#     "insights": [str]
#   }

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from dotenv import load_dotenv
from google import genai
from google.genai import types


def _load_planner_context_md() -> str:
    """
    Membaca dokumen konteks LLM untuk vega schema planner dari:
      ./external_knowledge/vega_schema_planner_context.md
    (relatif ke ./backend)
    """
    this_file = Path(__file__).resolve()
    backend_dir = this_file.parent
    ctx_path = backend_dir / "external_knowledge" / "vega_schema_planner_context.md"

    if not ctx_path.exists():
        raise FileNotFoundError(
            f"Context MD untuk vega schema planner tidak ditemukan: {ctx_path}"
        )

    return ctx_path.read_text(encoding="utf-8")


def _load_vega_examples() -> Dict[str, Any]:
    """
    Membaca semua contoh Vega-Lite dari:
      ./external_knowledge/vega_examples/
    
    Return:
      dict dengan key = nama file (tanpa .json), value = parsed JSON
    """
    this_file = Path(__file__).resolve()
    backend_dir = this_file.parent
    examples_dir = backend_dir / "external_knowledge" / "vega_examples"

    if not examples_dir.exists():
        return {}

    examples: Dict[str, Any] = {}
    for json_file in examples_dir.glob("*.json"):
        try:
            with open(json_file, "r", encoding="utf-8") as f:
                examples[json_file.stem] = json.load(f)
        except Exception as e:
            print(f"[WARN] Gagal load contoh Vega-Lite {json_file.name}: {e}")
            continue
    return examples


class VegaSchemaPlanner:
    """
    Planner Vega-Lite generasi 2:
    - Spec Vega-Lite dibangun deterministik di Python (tanpa LLM).
    - LLM hanya dipakai untuk narrative + insights berbasis ringkasan statistik.
    """

    def __init__(self, model_name: str = "gemini-2.5-flash-lite"):
        load_dotenv()
        api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError(
                "GOOGLE_API_KEY atau GEMINI_API_KEY tidak ditemukan di environment/.env."
            )
        self.client = genai.Client(api_key=api_key)
        self.model_name = model_name
        self.context_md = _load_planner_context_md()
        self.vega_examples = _load_vega_examples()

    # ------------------------------------------------------------------
    # 1. Utilitas: ambil data utama dari execution_results
    # ------------------------------------------------------------------

    @staticmethod
    def _pick_successful_result(
        execution_results: Dict[str, Dict[str, Any]]
    ) -> Tuple[List[str], List[Any]]:
        """
        Pilih satu hasil query yang:
        - error == None
        - row_count > 0

        Return:
          (cols, rows) dengan rows dalam bentuk apa adanya (tuple/list/dict).
        """
        if not execution_results:
            raise ValueError("execution_results kosong; tidak ada data untuk divisualisasikan.")

        for key, result in execution_results.items():
            if not result.get("error") and (result.get("row_count") or 0) > 0:
                cols = result.get("cols") or []
                rows = result.get("rows") or []
                if cols and rows:
                    return cols, rows

        raise ValueError(
            "Tidak ada hasil query yang sukses dengan data (row_count > 0) di execution_results."
        )

    @staticmethod
    def _rows_to_dicts(cols: List[str], rows: List[Any]) -> List[Dict[str, Any]]:
        """
        Konversi rows ke format list-of-dicts yang cocok untuk Vega-Lite data.values.

        - Jika sudah dict, dipakai apa adanya.
        - Jika tuple/list, dipetakan ke dict berdasar cols.
        """
        if not rows:
            return []

        if isinstance(rows[0], dict):
            # Asumsikan semua sudah dict
            return [dict(r) for r in rows]

        converted: List[Dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, (list, tuple)):
                continue
            row_dict: Dict[str, Any] = {}
            for idx, col_name in enumerate(cols):
                if idx < len(row):
                    row_dict[col_name] = row[idx]
            converted.append(row_dict)
        return converted

    # ------------------------------------------------------------------
    # 2. Infer schema dari kolom + sample data
    # ------------------------------------------------------------------

    @staticmethod
    def _infer_field_type(name: str, sample_values: List[Any]) -> str:
        """
        Heuristik tipe Vega-Lite: "quantitative" | "nominal" | "ordinal" | "temporal".
        - Berdasar nama kolom + tipe Python sample_values.
        """
        lname = name.lower()

        # Khusus tahun
        if "tahun" in lname or lname in {"year", "tahun_anggaran"}:
            return "ordinal"

        # Cek numeric vs non-numeric
        numeric_count = 0
        non_null_count = 0
        for v in sample_values:
            if v is None:
                continue
            non_null_count += 1
            if isinstance(v, (int, float)):
                numeric_count += 1
        if non_null_count > 0 and numeric_count == non_null_count:
            return "quantitative"

        # Bisa diperluas (tanggal string → temporal) kalau perlu
        return "nominal"

    @staticmethod
    def _collect_samples(data: List[Dict[str, Any]], col: str, max_samples: int = 50) -> List[Any]:
        samples: List[Any] = []
        for row in data:
            if col in row:
                samples.append(row[col])
            if len(samples) >= max_samples:
                break
        return samples

    def _infer_schema(
        self,
        cols: List[str],
        data_rows: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Bangun schema sederhana untuk membantu planner:
        {
          "columns": [..],
          "field_types": {col: "quantitative"/"nominal"/"ordinal"/"temporal"},
          "candidate_time_fields": [...],
          "candidate_region_fields": [...],
          "candidate_metric_fields": [...],
          "jenis_field": "jenis" atau None,
        }
        """
        field_types: Dict[str, str] = {}
        time_fields: List[str] = []
        region_fields: List[str] = []
        metric_fields: List[str] = []
        jenis_field: Optional[str] = None

        for col in cols:
            samples = self._collect_samples(data_rows, col)
            ftype = self._infer_field_type(col, samples)
            field_types[col] = ftype

        # kandidat "time" (tahun)
        for col in cols:
            lname = col.lower()
            if "tahun" in lname or lname in {"year", "tahun_anggaran"}:
                time_fields.append(col)

        # kandidat region (pulau/provinsi/pemda)
        for col in cols:
            lname = col.lower()
            if any(
                key in lname
                for key in (
                    "pulau",
                    "provinsi",
                    "kabupaten",
                    "kota",
                    "namapemda",
                    "nama_pemda",
                    "namapemda_std",
                )
            ):
                region_fields.append(col)

        # kandidat metric (value_/amount_/share_)
        for col in cols:
            lname = col.lower()
            if lname.startswith("value_") or lname.startswith("amount_") or "share" in lname:
                metric_fields.append(col)

        # fallback metric: pertama yang quantitative
        if not metric_fields:
            for col in cols:
                if field_types.get(col) == "quantitative":
                    metric_fields.append(col)

        # deteksi field jenis (Anggaran/Realisasi)
        for col in cols:
            if col.lower() == "jenis":
                jenis_field = col
                break

        return {
            "columns": cols,
            "field_types": field_types,
            "candidate_time_fields": time_fields,
            "candidate_region_fields": region_fields,
            "candidate_metric_fields": metric_fields,
            "jenis_field": jenis_field,
        }

    # ------------------------------------------------------------------
    # 3. build_viz_plan: high-level pilihan chart & role field
    # ------------------------------------------------------------------

    def build_viz_plan(
        self,
        intent: Dict[str, Any],
        sql_plan: Dict[str, Any],
        schema: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Menentukan "rencana visual" high-level dari kombinasi:
        - intent.operations
        - info waktu & region dari intent.time / intent.regions
        - kandidat field dari schema (time/region/metric/jenis)
        Tanpa Vega-Lite sama sekali.
        """
        operations: List[str] = intent.get("operations") or []
        ops_set = set(operations)

        time_fields: List[str] = schema.get("candidate_time_fields") or []
        region_fields: List[str] = schema.get("candidate_region_fields") or []
        metric_fields: List[str] = schema.get("candidate_metric_fields") or []
        field_types: Dict[str, str] = schema.get("field_types") or {}
        jenis_field: Optional[str] = schema.get("jenis_field")

        # Pilih field dasar
        time_field: Optional[str] = time_fields[0] if time_fields else None

        region_field: Optional[str] = None
        if region_fields:
            # Prioritas nama pemda → provinsi → pulau
            priorities = ["namapemda_std", "namapemda", "nama_pemda", "provinsi", "kabupaten", "kota", "pulau"]
            for p in priorities:
                for f in region_fields:
                    if p in f.lower():
                        region_field = f
                        break
                if region_field:
                    break
            if not region_field:
                region_field = region_fields[0]

        metric_field: Optional[str] = metric_fields[0] if metric_fields else None

        # Unit nilai: IDR miliar vs persen
        value_unit = "idr_billion"
        if metric_field:
            lname = metric_field.lower()
            if "share" in lname or "persen" in lname or "pct" in lname:
                value_unit = "percent"

        has_trend = "trend" in ops_set
        has_compare_regions = "compare_regions" in ops_set
        has_share = "share" in ops_set
        has_top_n = "top_n" in ops_set

        # Tahap 1: pilih chart_type dasar + x/y + base_series_field (abaikan 'jenis' dulu)
        chart_type = "bar"
        x_field: Optional[str] = None
        y_field: Optional[str] = metric_field
        base_series_field: Optional[str] = None
        facet_field: Optional[str] = None

        if has_trend and time_field and metric_field:
            # Tren waktu
            chart_type = "line"
            x_field = time_field
            y_field = metric_field
            if has_compare_regions and region_field:
                base_series_field = region_field

        elif has_share and region_field and metric_field:
            # Komposisi/share per region
            chart_type = "stacked_bar"
            x_field = region_field
            y_field = metric_field

        elif has_compare_regions and time_field and region_field and metric_field:
            # Perbandingan antar region sepanjang waktu → grouped bar
            chart_type = "grouped_bar"
            x_field = time_field
            y_field = metric_field
            base_series_field = region_field

        elif has_compare_regions and region_field and metric_field:
            # Perbandingan antar region tanpa waktu → bar
            chart_type = "bar"
            x_field = region_field
            y_field = metric_field

        elif has_top_n and region_field and metric_field:
            # Top-N region → bar
            chart_type = "bar"
            x_field = region_field
            y_field = metric_field

        elif time_field and metric_field:
            # fallback: ada waktu + metric → line
            chart_type = "line"
            x_field = time_field
            y_field = metric_field

        elif region_field and metric_field:
            chart_type = "bar"
            x_field = region_field
            y_field = metric_field

        else:
            # fallback terakhir: kalau hanya 1 metric_non_time → histogram
            chart_type = "histogram"
            x_field = metric_field
            y_field = None

        # Tahap 2: logika khusus 'jenis' (Anggaran/Realisasi) → selalu dipisah visualnya
        constraints = intent.get("constraints") or {}
        jenis_constraint_val = constraints.get("jenis")
        jenis_constraint = jenis_constraint_val.lower() if isinstance(jenis_constraint_val, str) else None
        multi_jenis = bool(jenis_field) and (jenis_constraint is None or jenis_constraint in ("", "both"))

        series_field: Optional[str] = base_series_field

        if multi_jenis:
            if has_compare_regions and has_trend and region_field and time_field and metric_field:
                # Trend antar region, dua jenis sekaligus:
                # - garis warna = region
                # - facet kolom = jenis (panel Anggaran vs Realisasi)
                chart_type = "line"
                x_field = time_field
                y_field = metric_field
                series_field = region_field
                facet_field = jenis_field
            elif has_compare_regions and region_field and metric_field and not has_trend:
                # Perbandingan region tanpa waktu:
                # - x = region
                # - warna = jenis (grouped bar Anggaran vs Realisasi per region)
                chart_type = "grouped_bar"
                x_field = region_field
                y_field = metric_field
                series_field = jenis_field
            elif not has_compare_regions and metric_field:
                # Tidak eksplisit bandingkan region → highlight jenis saja:
                # - jika ada waktu: line dengan dua garis (Anggaran vs Realisasi)
                if time_field:
                    chart_type = "line"
                    x_field = time_field
                    y_field = metric_field
                series_field = jenis_field
            # Kalau constraint.jenis sudah diset ke 1 jenis saja, multi_jenis = False dan jatuh ke base_series_field

        viz_plan: Dict[str, Any] = {
            "chart_type": chart_type,
            "x_field": x_field,
            "y_field": y_field,
            "series_field": series_field,
            "facet_field": facet_field,
            "value_unit": value_unit,
            "operations": operations,
            "field_types": field_types,
        }

        notes_for_visualizer = sql_plan.get("notes_for_visualizer") or ""
        viz_plan["notes_from_sql_planner"] = notes_for_visualizer

        return viz_plan


    # ------------------------------------------------------------------
    # 4. build_chart_blueprint: mapping ke encoding & transform
    # ------------------------------------------------------------------

    def build_chart_blueprint(
        self,
        viz_plan: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Mengubah viz_plan menjadi "blueprint" yang lebih dekat Vega:
        - Sudah menentukan field x/y/color/tooltip dan transform dasar.
        - BELUM menjadi Vega-Lite spec final (itu tugas render_vega_spec).
        """
        chart_type = viz_plan.get("chart_type")
        x_field = viz_plan.get("x_field")
        y_field = viz_plan.get("y_field")
        series_field = viz_plan.get("series_field")
        facet_field = viz_plan.get("facet_field")
        value_unit = viz_plan.get("value_unit") or "idr_billion"
        field_types: Dict[str, str] = viz_plan.get("field_types") or {}

        transforms: List[Dict[str, Any]] = []
        metric_field_for_transform = y_field

        # Kalau unit IDR miliar tapi field aslinya IDR penuh → buat field baru *_bil
        y_field_final = y_field
        metric_axis_title = ""
        if y_field:
            ftype = field_types.get(y_field, "quantitative")
            if value_unit == "percent":
                metric_axis_title = "Persentase (%)"
                y_field_final = y_field
            elif ftype == "quantitative":
                # default: bagi 1e9 → miliar Rupiah
                y_field_final = f"{y_field}_bil"
                metric_axis_title = "Nilai (dalam Miliar Rupiah)"
                transforms.append(
                    {
                        "calculate": f"datum['{y_field}'] / 1000000000",
                        "as": y_field_final,
                    }
                )
            else:
                # fallback: langsung pakai field-nya
                metric_axis_title = "Nilai"
                y_field_final = y_field
        else:
            metric_axis_title = "Nilai"

        # Encoding dasar
        encoding: Dict[str, Any] = {}

        if x_field:
            encoding["x"] = {
                "field": x_field,
                "type": field_types.get(x_field, "ordinal"),
                "axis": {"title": x_field},
            }

        if y_field_final:
            encoding["y"] = {
                "field": y_field_final,
                "type": "quantitative",
                "axis": {"title": metric_axis_title},
            }

        if series_field:
            encoding["color"] = {
                "field": series_field,
                "type": field_types.get(series_field, "nominal"),
                "legend": {"title": series_field},
            }

        if facet_field:
            encoding["column"] = {
                "field": facet_field,
                "type": field_types.get(facet_field, "nominal"),
                "title": facet_field,
            }

        # Tooltip: tampilkan semua field penting
        tooltip_fields: List[str] = []
        for f in [x_field, series_field, facet_field, y_field_final]:
            if f and f not in tooltip_fields:
                tooltip_fields.append(f)

        if tooltip_fields:
            encoding["tooltip"] = [
                {
                    "field": f,
                    "type": "quantitative" if field_types.get(f) == "quantitative" or f == y_field_final else "nominal",
                }
                for f in tooltip_fields
            ]

        # Mapping mark dari chart_type
        if chart_type == "line":
            mark: Any = {"type": "line", "point": True}
        elif chart_type in ("bar", "grouped_bar", "stacked_bar"):
            mark = {"type": "bar"}
            # stacked vs grouped
            if chart_type == "stacked_bar":
                if "y" in encoding and "color" in encoding:
                    encoding["y"]["stack"] = "normalize" if viz_plan.get("value_unit") == "percent" else "zero"
        elif chart_type == "histogram":
            mark = {"type": "bar"}
        else:
            # fallback chart
            mark = {"type": "bar"}

        # Title generik; story yang bagus dibuat di narrative LLM
        title_parts: List[str] = []
        if "trend" in (viz_plan.get("operations") or []):
            title_parts.append("Tren")
        if "compare_regions" in (viz_plan.get("operations") or []):
            title_parts.append("Perbandingan wilayah")
        if "share" in (viz_plan.get("operations") or []):
            title_parts.append("Porsi/komposisi")
        chart_title = " - ".join(title_parts) if title_parts else "Visualisasi APBD"

        blueprint: Dict[str, Any] = {
            "chart_type": chart_type,
            "mark": mark,
            "encoding": encoding,
            "transform": transforms,
            "title": chart_title,
            "value_unit": value_unit,
        }

        return blueprint

    # ------------------------------------------------------------------
    # 5. render_vega_spec: bangun Vega-Lite v5 lengkap (termasuk data)
    # ------------------------------------------------------------------

    @staticmethod
    def render_vega_spec(
        chart_blueprint: Dict[str, Any],
        data_rows: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Membangun Vega-Lite spec v5 dari blueprint + data.
        TIDAK ada LLM di sini.
        """
        mark = chart_blueprint.get("mark") or {"type": "bar"}
        encoding = chart_blueprint.get("encoding") or {}
        transforms = chart_blueprint.get("transform") or []
        title = chart_blueprint.get("title") or "Visualisasi APBD"

        spec: Dict[str, Any] = {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "description": "Visualisasi data APBD (dibangun deterministik dari hasil SQL).",
            "data": {"values": data_rows},
            "mark": mark,
            "encoding": encoding,
            "title": title,
            "width": "container",
            "height": 400,
        }

        if transforms:
            spec["transform"] = transforms

        # Config dasar bisa ditambahkan di sini kalau mau
        spec["config"] = {
            "axis": {"labelFontSize": 11, "titleFontSize": 12},
            "legend": {"labelFontSize": 11, "titleFontSize": 12},
        }

        return spec

    # ------------------------------------------------------------------
    # 6. summary_stats: ringkasan ringan untuk narrative
    # ------------------------------------------------------------------

    @staticmethod
    def _compute_summary_stats(
        schema: Dict[str, Any],
        data_rows: List[Dict[str, Any]],
        viz_plan: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Hitung statistik ringan untuk membantu LLM menulis narrative:
        - jumlah baris
        - domain tahun (kalau ada)
        - daftar region (dibatasi)
        - nilai minimum/maksimum metric
        """
        row_count = len(data_rows)
        chart_type = viz_plan.get("chart_type")

        # time_field: hanya dipakai eksplisit kalau memang sumbu waktu
        time_field = viz_plan.get("x_field") if chart_type == "line" else None
        if time_field and time_field not in schema.get("candidate_time_fields", []):
            time_field = None

        # region_field untuk ringkasan: ambil dari schema, bukan dari series_field
        candidate_regions = schema.get("candidate_region_fields") or []
        region_field = candidate_regions[0] if candidate_regions else None

        metric_field = viz_plan.get("y_field") or None

        years: List[Any] = []
        regions: List[Any] = []
        metric_values: List[float] = []

        for row in data_rows:
            if time_field and time_field in row and row[time_field] is not None:
                years.append(row[time_field])
            if region_field and region_field in row and row[region_field] is not None:
                regions.append(row[region_field])
            if metric_field and metric_field in row and isinstance(row[metric_field], (int, float)):
                metric_values.append(float(row[metric_field]))

        years_unique = sorted(set(years)) if years else []
        regions_unique = sorted(set(regions)) if regions else []

        max_metric: Optional[float] = max(metric_values) if metric_values else None
        min_metric: Optional[float] = min(metric_values) if metric_values else None

        return {
            "row_count": row_count,
            "time_field": time_field,
            "years": years_unique[:50],
            "region_field": region_field,
            "regions": regions_unique[:50],
            "metric_field": metric_field,
            "metric_min": min_metric,
            "metric_max": max_metric,
        }


    # ------------------------------------------------------------------
    # 7. generate_narrative: SATU-SATUNYA tempat LLM dipakai
    # ------------------------------------------------------------------

    def _build_narrative_prompt(
        self,
        intent: Dict[str, Any],
        viz_plan: Dict[str, Any],
        chart_blueprint: Dict[str, Any],
        summary_stats: Dict[str, Any],
    ) -> str:
        """
        Susun prompt LLM untuk menghasilkan narrative + insights.
        TIDAK mengirim execution_results mentah (rows).
        Hanya mengirim:
          - context_md,
          - ringkasan intent,
          - viz_plan,
          - chart_blueprint (tanpa data),
          - summary_stats.
        + contoh Vega-Lite (vega_examples) sebagai referensi gaya (bukan data).
        """
        # Intent yang dipakai cukup ringkas
        intent_for_llm = {
            "query_original": intent.get("query_original") or intent.get("query"),
            "query_normalized": intent.get("query_normalized"),
            "operations": intent.get("operations"),
            "time": intent.get("time"),
            "regions": intent.get("regions"),
        }

        chart_info = {
            "chart_type": viz_plan.get("chart_type"),
            "x_field": viz_plan.get("x_field"),
            "y_field": viz_plan.get("y_field"),
            "series_field": viz_plan.get("series_field"),
            "facet_field": viz_plan.get("facet_field"),
            "value_unit": viz_plan.get("value_unit"),
        }

        payload = {
            "intent": intent_for_llm,
            "chart_plan": chart_info,
            "summary_stats": summary_stats,
        }

        payload_json = json.dumps(payload, ensure_ascii=False, indent=2)

        # Contoh Vega bisa membantu LLM memahami tipe chart, tapi bukan data pipeline
        examples_json = json.dumps(self.vega_examples, ensure_ascii=False, indent=2) if self.vega_examples else "{}"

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

    @staticmethod
    def _extract_narrative_json(raw_text: str) -> Dict[str, Any]:
        """
        Parse keluaran LLM yang seharusnya JSON dengan field:
          - narrative: str
          - insights: list[str]
        """
        text = raw_text.strip()
        if text.startswith("```"):
            # buang ```json / ``` dan penutupnya
            text = text.lstrip("`")
            if text.lower().startswith("json"):
                text = text[4:]
            text = text.strip()
            if text.endswith("```"):
                text = text[: -3].strip()

        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise ValueError(f"Tidak ditemukan JSON valid dalam respons LLM narrative: {text!r}")

        json_str = text[start : end + 1]
        data = json.loads(json_str)

        narrative = data.get("narrative")
        if not isinstance(narrative, str):
            narrative = ""
        insights = data.get("insights")
        if not isinstance(insights, list):
            insights = []
        insights_clean = [str(x) for x in insights]

        return {"narrative": narrative, "insights": insights_clean}

    def generate_narrative(
        self,
        intent: Dict[str, Any],
        viz_plan: Dict[str, Any],
        chart_blueprint: Dict[str, Any],
        summary_stats: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Satu-satunya titik pemanggilan LLM di planner ini.
        Menghasilkan:
          { "narrative": str, "insights": [str] }
        """
        prompt = self._build_narrative_prompt(
            intent=intent,
            viz_plan=viz_plan,
            chart_blueprint=chart_blueprint,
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
            # fallback ekstrak manual dari candidates
            parts: List[str] = []
            try:
                for p in resp.candidates[0].content.parts:
                    if hasattr(p, "text") and p.text:
                        parts.append(p.text)
                raw_text = "\n".join(parts).strip()
            except Exception as e:
                raise RuntimeError(f"Tidak dapat mengekstrak teks narrative dari respons Gemini: {e}")

        try:
            parsed = self._extract_narrative_json(raw_text)
            return parsed
        except Exception as e:
            # Fallback: pakai raw_text sebagai narrative polos
            return {
                "narrative": raw_text.strip(),
                "insights": [],
            }

    # ------------------------------------------------------------------
    # 8. API utama: create_vega_schema
    # ------------------------------------------------------------------

    def create_vega_schema(
        self,
        intent: Dict[str, Any],
        sql_plan: Dict[str, Any],
        execution_results: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Titik masuk utama untuk orchestrator:
        - ambil satu hasil query yang sukses dari execution_results,
        - infer schema,
        - build viz_plan (rule-based),
        - build chart_blueprint (pure Python),
        - render Vega-Lite spec (pure Python),
        - generate narrative + insights (LLM, TANPA mengirim raw rows).
        """
        if not execution_results:
            raise ValueError("execution_results tidak boleh kosong.")

        cols, raw_rows = self._pick_successful_result(execution_results)
        data_rows = self._rows_to_dicts(cols, raw_rows)
        if not data_rows:
            raise ValueError("Tidak ada baris data yang bisa digunakan untuk visualisasi.")

        schema = self._infer_schema(cols, data_rows)
        viz_plan = self.build_viz_plan(intent=intent, sql_plan=sql_plan, schema=schema)
        chart_blueprint = self.build_chart_blueprint(viz_plan=viz_plan)
        vega_spec = self.render_vega_spec(chart_blueprint=chart_blueprint, data_rows=data_rows)
        summary_stats = self._compute_summary_stats(schema=schema, data_rows=data_rows, viz_plan=viz_plan)
        narrative_bundle = self.generate_narrative(
            intent=intent,
            viz_plan=viz_plan,
            chart_blueprint=chart_blueprint,
            summary_stats=summary_stats,
        )

        result = {
            "vega_spec": vega_spec,
            "narrative": narrative_bundle.get("narrative", ""),
            "insights": narrative_bundle.get("insights") or [],
        }
        return result
