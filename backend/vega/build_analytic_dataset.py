# ./backend/vega/build_analytic_dataset.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Semantic Layer #1 – AnalyticDataset Shaper
#
# Fungsi:
# - Mengambil execution_results (hasil SQLExecutor) + selection (hasil AccountSelector/IntentNormalizer)
# - Memilih satu hasil query yang sukses (dengan heuristik defensif)
# - Mengubah rows mentah menjadi satu "AnalyticDataset" yang rapi dan konsisten:
#     * grain = kombinasi dimensi (tahun / region / jenis / measure)
#     * value = satu kolom numerik utama (mis. value_idr)
# - Melakukan agregasi minimal:
#     * GROUP BY [year?, region?, jenis?, measure?] → SUM(value)
#
# Catatan:
# - Di layer ini belum ada operasi analitik "tingkat tinggi" (share, growth, top_n, dll.).
#   Itu tugas Semantic Layer #2 (apply_operations).
# - Fokus: bikin bentuk data yang "tidy" dan stabil, tapi tetap membawa
#   field tambahan penting (pulau, provinsi, account_key, region_level, dll.)
#   supaya engine berikutnya bisa bikin kelompok wilayah, region group, dsb.

from typing import Any, Dict, List, Optional, Tuple


AnalyticDataset = Dict[str, Any]


# ---------------------------------------------------------------------------
# 1. Pemilihan hasil query (kalau ada lebih dari satu)
# ---------------------------------------------------------------------------

def _score_result(result: Dict[str, Any]) -> int:
    """
    Beri "skor kelayakan" untuk satu hasil query.

    Semakin tinggi skor, semakin besar kemungkinan query ini cocok
    untuk jadi sumber AnalyticDataset utama.

    Heuristik:
    +3 kalau punya kolom nilai (value_idr / value / numeric yang konsisten)
    +2 kalau punya minimal satu kolom region (namapemda_std / provinsi / pulau)
    +2 kalau punya satu kolom waktu (tahun / tahun_anggaran / year)
    -1 kalau row_count terlalu besar (mis. > 200k) → penalti dikit supaya kita
       cenderung pilih query yang sudah agak diringkas.
    """
    cols = result.get("cols") or []
    rows = result.get("rows") or []
    row_count = result.get("row_count") or len(rows)
    cols_lower = {c.lower() for c in cols}

    score = 0

    # nilai
    if "value_idr" in cols_lower or "value" in cols_lower or "nilai" in cols_lower:
        score += 3

    # region
    if any(
        c in cols_lower
        for c in (
            "namapemda_std",
            "nama_pemda",
            "namapemda",
            "provinsi",
            "pulau",
        )
    ):
        score += 2

    # waktu
    if any(c in cols_lower for c in ("tahun", "tahun_anggaran", "year")):
        score += 2

    # penalti kalau terlalu gemuk (tetap boleh kepilih kalau tidak ada yang lain)
    if row_count and row_count > 200_000:
        score -= 1

    return score


def _pick_successful_result(
    execution_results: Dict[str, Dict[str, Any]]
) -> Tuple[str, List[str], List[Any]]:
    """
    Pilih satu hasil query yang:
    - error == None
    - row_count > 0
    - punya skor heuristik terbaik

    Return:
      (query_key, cols, rows)

    Di tahap berikutnya, cols + rows akan dikonversi ke list-of-dicts.
    """
    if not execution_results:
        raise ValueError("execution_results kosong; tidak ada data untuk diproses.")

    candidates: List[Tuple[str, Dict[str, Any], int]] = []

    for key, result in execution_results.items():
        if result.get("error"):
            continue
        row_count = result.get("row_count") or 0
        cols = result.get("cols") or []
        rows = result.get("rows") or []
        if not cols or not rows or row_count <= 0:
            continue
        score = _score_result(result)
        candidates.append((key, result, score))

    if not candidates:
        raise ValueError(
            "Tidak ada hasil query yang sukses dengan data (row_count > 0) di execution_results."
        )

    # Urutkan: skor tinggi dulu, kalau seri row_count kecil dulu
    candidates.sort(key=lambda x: (-x[2], x[1].get("row_count") or 0))
    best_key, best_result, _ = candidates[0]

    cols = best_result.get("cols") or []
    rows = best_result.get("rows") or []
    return best_key, cols, rows


# ---------------------------------------------------------------------------
# 2. Utilitas konversi rows + deteksi dimensi
# ---------------------------------------------------------------------------

def _rows_to_dicts(cols: List[str], rows: List[Any]) -> List[Dict[str, Any]]:
    """
    Konversi rows ke format list-of-dicts yang lebih enak dipakai Python.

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


def _detect_time_dim(cols: List[str]) -> Optional[str]:
    """
    Deteksi kolom waktu (tahun) dari nama kolom.
    Heuristik sederhana: cari 'tahun', 'tahun_anggaran', 'year'.
    """
    candidates = []
    for c in cols:
        lc = c.lower()
        if "tahun" in lc or lc in {"tahun_anggaran", "year"}:
            candidates.append(c)

    if not candidates:
        return None

    # Prioritas nama yang paling "jelas"
    priority = ["tahun_anggaran", "tahun", "year"]
    for p in priority:
        for c in candidates:
            if c.lower() == p:
                return c

    # fallback: pertama saja
    return candidates[0]


def _detect_region_dim(cols: List[str]) -> Optional[str]:
    """
    Deteksi kolom region utama dari nama kolom.
    Urutan prioritas:
    - namapemda_std (karena sudah normalized & bisa prov/kab/kota)
    - nama_pemda / namapemda
    - provinsi
    - pulau
    """
    candidates = []
    for c in cols:
        lc = c.lower()
        if any(
            key in lc
            for key in (
                "namapemda_std",
                "nama_pemda",
                "namapemda",
                "provinsi",
                "pulau",
            )
        ):
            candidates.append(c)

    if not candidates:
        return None

    priority = ["namapemda_std", "nama_pemda", "namapemda", "provinsi", "pulau"]
    for p in priority:
        for c in candidates:
            if p in c.lower():
                return c

    return candidates[0]


def _detect_jenis_dim(cols: List[str]) -> Optional[str]:
    """
    Deteksi kolom 'jenis' (Anggaran/Realisasi).
    Biasanya namanya 'jenis'.
    """
    for c in cols:
        if c.lower() == "jenis":
            return c
    return None


def _detect_measure_dim(cols: List[str]) -> Optional[str]:
    """
    Deteksi kolom measure (nama akun/measure).

    Heuristik APBD:
    - label_short / level3a / level2a → nama akun manusiawi
    - account_key                   → kode akun
    - fallback generik:
      'measure', 'nama_akun', 'namaakun', 'akun_label', 'uraian', 'deskripsi'
    """
    # Khusus APBD: label akun
    priority = ["label_short", "level3a", "level2a", "account_key"]
    for p in priority:
        for c in cols:
            if c.lower() == p:
                return c

    # Generik
    for c in cols:
        lc = c.lower()
        if lc in {"measure", "nama_akun", "namaakun", "akun_label"}:
            return c

    for c in cols:
        lc = c.lower()
        if any(key in lc for key in ("uraian", "deskripsi", "deskripsi_akun")):
            return c

    return None


def _detect_value_field(cols: List[str], rows: List[Dict[str, Any]]) -> str:
    """
    Deteksi kolom numeric utama sebagai 'value'.

    Heuristik:
    - prioritaskan nama yang mengandung 'value_idr', 'value', 'nilai', 'amount', 'jumlah', 'total'
    - kalau tidak ada, pilih kolom pertama yang selalu numeric (int/float) pada beberapa sample row.
    """
    # 1) kandidat by name
    name_priority = ["value_idr", "value", "nilai", "amount", "jumlah", "total"]
    lower_map = {c.lower(): c for c in cols}

    for p in name_priority:
        if p in lower_map:
            return lower_map[p]

    # 2) detect purely numeric column from sample
    max_samples = min(50, len(rows))
    for c in cols:
        numeric_count = 0
        non_null_count = 0
        for row in rows[:max_samples]:
            if c not in row:
                continue
            v = row[c]
            if v is None:
                continue
            non_null_count += 1
            if isinstance(v, (int, float)):
                numeric_count += 1
        if non_null_count > 0 and numeric_count == non_null_count:
            return c

    raise ValueError("Tidak dapat menemukan kolom numeric utama untuk value.")


def _summarize_selection(selection: Dict[str, Any]) -> Dict[str, Any]:
    """
    Ringkasan ringan dari selection untuk disimpan di meta AnalyticDataset.
    Tujuannya hanya supaya jejak intent tetap ada.
    """
    if not isinstance(selection, dict):
        return {}

    return {
        "query_original": selection.get("query_original"),
        "query_normalized": selection.get("query_normalized"),
        "operations": selection.get("operations"),
        "time": selection.get("time"),
        "regions": selection.get("regions"),
        "constraints": selection.get("constraints"),
        "selection_strategy": selection.get("selection_strategy"),
        "selected_accounts_count": len(selection.get("selected_accounts") or []),
    }


# ---------------------------------------------------------------------------
# 3. Builder utama AnalyticDataset
# ---------------------------------------------------------------------------

def build_analytic_dataset(
    selection: Dict[str, Any],
    execution_results: Dict[str, Dict[str, Any]],
) -> AnalyticDataset:
    """
    Titik masuk utama Semantic Layer #1.

    Input:
      - selection        : JSON dari AccountSelector/IntentNormalizer
      - execution_results: dict hasil SQLExecutor

    Output:
      AnalyticDataset dengan bentuk:

      {
        "grain": "year_region_jenis_measure",
        "time_dim": "year",        # nama canonical (atau None)
        "region_dim": "region",
        "jenis_dim": "jenis",
        "measure_dim": "measure",  # atau None
        "value_field": "value",
        "meta": {...},
        "rows": [
          {
            "year": 2015,
            "region": "Provinsi Jawa Barat",
            "jenis": "Realisasi",
            "measure": "Belanja Pegawai",
            "value": 123.0,
            "pulau": "Jawa",          # opsional
            "provinsi": "Provinsi Jawa Barat",  # opsional
            "region_level": "provinsi",         # opsional
            "account_key": "511. Belanja Pegawai",  # opsional
          },
          ...
        ]
      }
    """
    query_key, cols, raw_rows = _pick_successful_result(execution_results)
    rows = _rows_to_dicts(cols, raw_rows)
    if not rows:
        raise ValueError("Tidak ada baris data yang bisa digunakan di AnalyticDataset.")

    # Deteksi dimensi utama
    time_col = _detect_time_dim(cols)
    region_col = _detect_region_dim(cols)
    jenis_col = _detect_jenis_dim(cols)
    measure_col = _detect_measure_dim(cols)
    value_src = _detect_value_field(cols, rows)

    # Field tambahan yang ingin kita bawa ke rows AnalyticDataset
    extra_region_fields = {
        "pulau": None,
        "provinsi": None,
        "namapemda_std": None,
        "region_level": None,
        "account_key": None,
    }
    for f in list(extra_region_fields.keys()):
        for c in cols:
            if c.lower() == f:
                extra_region_fields[f] = c
                break

    # Constraints jenis dari selection (kalau ada)
    constraints = selection.get("constraints") or {}
    constraint_jenis = constraints.get("jenis")

    # Deteksi apakah jenis difilter tunggal (dari data)
    jenis_filtered_single = False
    jenis_single_value: Optional[Any] = None
    if jenis_col:
        distinct_jenis = {r.get(jenis_col) for r in rows if r.get(jenis_col) is not None}
        if len(distinct_jenis) == 1:
            jenis_filtered_single = True
            jenis_single_value = next(iter(distinct_jenis))

    # Kalau tidak ada kolom jenis, tapi intent mengunci jenis (Anggaran/Realisasi)
    if not jenis_col and constraint_jenis:
        jenis_filtered_single = True
        jenis_single_value = constraint_jenis

    # Measure dim: jika hanya satu nilai → boleh dianggap terkunci
    measure_filtered_single = False
    measure_single_value: Optional[Any] = None
    if measure_col:
        distinct_measure = {r.get(measure_col) for r in rows if r.get(measure_col) is not None}
        if len(distinct_measure) == 1:
            measure_filtered_single = True
            measure_single_value = next(iter(distinct_measure))

    # Definisikan dimensi canonical yang aktif untuk GROUP BY
    dims: List[str] = []
    if time_col:
        dims.append("year")
    if region_col:
        dims.append("region")
    if jenis_col and not jenis_filtered_single:
        dims.append("jenis")
    if measure_col and not measure_filtered_single:
        dims.append("measure")

    grain = "_".join(dims) if dims else "value_only"

    # Agregasi: GROUP BY dimensi aktif, SUM(value_src)
    # + simpan satu example_row untuk isi extra fields (pulau, provinsi, dsb.)
    aggregator: Dict[Tuple[Any, ...], Dict[str, Any]] = {}

    for r in rows:
        key_parts: List[Any] = []
        if time_col:
            key_parts.append(r.get(time_col))
        if region_col:
            key_parts.append(r.get(region_col))
        if jenis_col and not jenis_filtered_single:
            key_parts.append(r.get(jenis_col))
        if measure_col and not measure_filtered_single:
            key_parts.append(r.get(measure_col))

        key = tuple(key_parts) if key_parts else ("__all__",)

        v = r.get(value_src)
        if not isinstance(v, (int, float)):
            # nilai non-numeric diabaikan
            continue

        if key not in aggregator:
            aggregator[key] = {
                "value": 0.0,
                "example_row": r,
            }

        aggregator[key]["value"] += float(v)

    # Bangun rows canonical
    analytic_rows: List[Dict[str, Any]] = []
    for key, agg in aggregator.items():
        value = agg["value"]
        example_row = agg["example_row"]
        row_out: Dict[str, Any] = {}
        idx = 0

        # year
        if time_col:
            row_out["year"] = key[idx]
            idx += 1

        # region (canonical)
        if region_col:
            row_out["region"] = key[idx]
            idx += 1

        # jenis
        if jenis_col and not jenis_filtered_single:
            row_out["jenis"] = key[idx]
            idx += 1
        else:
            # jenis tunggal (dari data atau constraints) → tetap disimpan untuk narasi/label
            if jenis_single_value is not None:
                row_out["jenis"] = jenis_single_value

        # measure
        if measure_col and not measure_filtered_single:
            row_out["measure"] = key[idx]
            idx += 1
        elif measure_single_value is not None:
            row_out["measure"] = measure_single_value

        # nilai agregat
        row_out["value"] = value

        # Field tambahan: pulau/provinsi/namapemda_std/region_level/account_key
        for logical_name, src_col in extra_region_fields.items():
            if src_col and src_col in example_row:
                row_out[logical_name] = example_row.get(src_col)

        analytic_rows.append(row_out)

    if not analytic_rows:
        raise ValueError("Setelah agregasi, tidak ada baris analytic_rows yang valid (semua nilai non-numeric?).")

    meta: Dict[str, Any] = {
        "time_dim_source": time_col,
        "region_dim_source": region_col,
        "jenis_dim_source": jenis_col or ("__from_constraints__" if jenis_single_value is not None else None),
        "measure_dim_source": measure_col,
        "value_source_field": value_src,
        "value_unit": "idr_raw",  # asumsi awal; bisa diubah di layer berikutnya
        "source_query_key": query_key,
        "row_count_before_agg": len(rows),
        "row_count_after_agg": len(analytic_rows),
        "jenis_filtered_single": jenis_filtered_single,
        "jenis_single_value": jenis_single_value,
        "measure_filtered_single": measure_filtered_single,
        "measure_single_value": measure_single_value,
        "extra_fields_source": extra_region_fields,
        "selection_summary": _summarize_selection(selection),
    }

    analytic_dataset: AnalyticDataset = {
        "grain": grain,
        "time_dim": "year" if time_col else None,
        "region_dim": "region" if region_col else None,
        "jenis_dim": "jenis" if jenis_single_value is not None or jenis_col else None,
        "measure_dim": "measure" if measure_col else None,
        "value_field": "value",
        "meta": meta,
        "rows": analytic_rows,
    }

    return analytic_dataset
