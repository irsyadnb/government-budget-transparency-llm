#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# File: ./backend/region_resolver.py
#
# Fungsi:
# - Membaca ./warehouse/csv/dim_region.csv
# - Mengambil daftar unik `namapemda_std`
# - Menyediakan fungsi fuzzy-matching untuk mengubah input user/LLM
#   ("Kabupaten Majalengka", "Kab Majalebka", dsb.)
#   ke bentuk kanonik di dim_region (mis. "Kab. Majalengka").
#
# Implementasi fuzzy dengan `difflib` (built-in) supaya tidak butuh dependency eksternal.
# Kalau nanti mau ganti ke rapidfuzz, cukup ubah bagian skor/threshold.

from __future__ import annotations

import csv
import difflib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Tuple, Optional


@dataclass
class RegionResolver:
    all_namapemda: List[str]
    lower_to_canonical: Dict[str, str]
    cutoff: float = 0.82  # threshold kemiripan minimal

    @classmethod
    def from_default_csv(cls, cutoff: float = 0.82) -> "RegionResolver":
        """
        Cari dim_region.csv di:
          ./warehouse/csv/dim_region.csv
        relatif terhadap ./backend/region_resolver.py
        """
        this_file = Path(__file__).resolve()
        project_root = this_file.parent  # ./backend → root
        dim_region_csv = project_root / "warehouse" / "csv" / "dim_region.csv"

        if not dim_region_csv.exists():
            raise FileNotFoundError(f"dim_region.csv tidak ditemukan di: {dim_region_csv}")

        all_names: List[str] = []
        lower_to_canonical: Dict[str, str] = {}
        seen = set()

        with dim_region_csv.open("r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            if "namapemda_std" not in reader.fieldnames:
                raise RuntimeError(
                    f"Kolom 'namapemda_std' tidak ditemukan di {dim_region_csv} "
                    f"(field: {reader.fieldnames})"
                )
            for row in reader:
                raw = (row.get("namapemda_std") or "").strip()
                if not raw:
                    continue
                if raw in seen:
                    continue
                seen.add(raw)
                all_names.append(raw)
                lower_to_canonical[raw.lower()] = raw

        return cls(all_namapemda=all_names, lower_to_canonical=lower_to_canonical, cutoff=cutoff)

    # ------------------------------------------------------------------

    def _resolve_single(self, raw: str) -> Tuple[str, bool, float]:
        """
        Resolve satu nama:
        - Kalau sudah persis sama (case-insensitive) dengan salah satu namapemda_std → pakai itu.
        - Kalau tidak, pakai difflib.get_close_matches.
        - Return:
            (nama_final, changed, similarity_score)
        """
        if not raw:
            return raw, False, 0.0

        norm = raw.strip()
        key = norm.lower()

        # Exact match (ignore case)
        if key in self.lower_to_canonical:
            return self.lower_to_canonical[key], False, 1.0

        # Fuzzy match pakai difflib
        # (difflib pakai ratio internal; cutoff di sini kira-kira ">=cutoff")
        candidates = difflib.get_close_matches(norm, self.all_namapemda, n=1, cutoff=self.cutoff)
        if not candidates:
            # Tidak ketemu apa pun di atas cutoff → biarkan apa adanya
            return norm, False, 0.0

        best = candidates[0]
        score = difflib.SequenceMatcher(a=norm.lower(), b=best.lower()).ratio()
        return best, True, score

    def resolve_list(self, raw_list: List[str]) -> Tuple[List[str], List[str]]:
        """
        Resolve daftar nama (include_namapemda).
        Return:
          - resolved_names (unik, urutan dipertahankan)
          - notes (daftar string catatan perubahan)
        """
        resolved: List[str] = []
        notes: List[str] = []

        for raw in raw_list or []:
            if not raw:
                continue
            final, changed, score = self._resolve_single(raw)
            resolved.append(final)
            if changed:
                notes.append(f'"{raw}" → "{final}" (similarity={score:.2f})')

        # dedupe sambil jaga urutan
        seen = set()
        uniq: List[str] = []
        for name in resolved:
            if name not in seen:
                seen.add(name)
                uniq.append(name)

        return uniq, notes

    # ------------------------------------------------------------------

    def apply_to_intent(self, intent: Dict[str, Any]) -> None:
        """
        Mutasi in-place:
        - intent["regions"]["include_namapemda"] disamakan dengan canonical dim_region.
        - Tambah catatan ke intent["notes_for_sql_planner"] kalau ada perubahan.
        """
        regions = intent.get("regions") or {}
        raw_names = regions.get("include_namapemda") or []

        resolved, notes = self.resolve_list(raw_names)

        regions["include_namapemda"] = resolved
        intent["regions"] = regions

        if notes:
            note_str = "Resolusi nama daerah (dim_region.csv): " + "; ".join(notes)
            prev = (intent.get("notes_for_sql_planner") or "").strip()
            if prev:
                intent["notes_for_sql_planner"] = prev + "\n" + note_str
            else:
                intent["notes_for_sql_planner"] = note_str
