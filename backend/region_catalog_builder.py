#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Bangun katalog wilayah dari dim_region.csv untuk dipakai resolusi nama (fuzzy match).

Input:
  ./warehouse/csv/dim_region.csv

Output:
  ./backend/external_knowledge/region_catalog.json

Struktur JSON:
{
  "pulau": ["Sumatera", "Jawa", ...],
  "provinsi": ["Provinsi Aceh", "Provinsi Jawa Barat", ...],
  "pemda": ["Kab. Aceh Barat", "Kota Bandung", ...],
  "min_year": 2005,
  "max_year": 2025
}
"""

import csv
import json
from pathlib import Path
from typing import Dict, Set


def build_region_catalog() -> None:
    this_file = Path(__file__).resolve()
    project_root = this_file.parent  # ./backend
    csv_path = project_root / "warehouse" / "csv" / "dim_region.csv"
    out_dir = project_root / "external_knowledge"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "region_catalog.json"

    if not csv_path.exists():
        raise FileNotFoundError(f"dim_region.csv tidak ditemukan di: {csv_path}")

    pulau: Set[str] = set()
    provinsi: Set[str] = set()
    pemda: Set[str] = set()
    min_year = None
    max_year = None

    with csv_path.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            p_pulau = (row.get("pulau") or "").strip()
            p_prov = (row.get("provinsi") or "").strip()
            p_pemda = (row.get("namapemda_std") or "").strip()

            if p_pulau:
                pulau.add(p_pulau)
            if p_prov:
                provinsi.add(p_prov)
            if p_pemda:
                pemda.add(p_pemda)

            try:
                fy = int(row.get("first_year_seen") or 0)
                ly = int(row.get("last_year_seen") or 0)
            except ValueError:
                fy = ly = 0

            if fy:
                min_year = fy if min_year is None else min(min_year, fy)
            if ly:
                max_year = ly if max_year is None else max(max_year, ly)

    catalog: Dict[str, object] = {
        "pulau": sorted(pulau),
        "provinsi": sorted(provinsi),
        "pemda": sorted(pemda),
        "min_year": min_year,
        "max_year": max_year,
    }

    out_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Katalog wilayah disimpan ke: {out_path}")


if __name__ == "__main__":
    build_region_catalog()
