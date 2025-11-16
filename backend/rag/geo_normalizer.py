# geo_normalizer.py
# -*- coding: utf-8 -*-
import re
from typing import Dict, Any, List

try:
    # Lebih akurat kalau ada
    from rapidfuzz import process, fuzz
    _HAVE_RF = True
except Exception:
    from difflib import get_close_matches
    _HAVE_RF = False

# --------- KANON WILAYAH (ringkas, bisa diperluas) ----------
_CANON_ISLANDS = [
    "Jawa", "Sumatera", "Kalimantan", "Sulawesi", "Papua", "Maluku", "Bali", "Nusa Tenggara"
]
# alias umum & salah ketik
_ALIAS_TO_CANON = {
    # Jawa
    "jawa": "Jawa", "jowo": "Jawa", "java": "Jawa",
    # Sumatera
    "sumatera": "Sumatera", "sumatra": "Sumatera", "smtr": "Sumatera",
    # Kalimantan
    "kalimantan": "Kalimantan", "borneo": "Kalimantan",
    # Sulawesi
    "sulawesi": "Sulawesi", "celebes": "Sulawesi",
    # Papua
    "papua": "Papua", "irian": "Papua", "irian jaya": "Papua",
    # Maluku
    "maluku": "Maluku", "moluccas": "Maluku",
    # Bali
    "bali": "Bali",
    # Nusa Tenggara
    "nusatenggara": "Nusa Tenggara", "nusa tenggara": "Nusa Tenggara",
    "ntt": "Nusa Tenggara", "ntb": "Nusa Tenggara",
}

# normalisasi cakupan
_CAKUPAN_ALIASES = {
    "pulau": {"pulau", "pulaw", "pualu", "island", "kepulauan"},
    "provinsi": {"provinsi", "province", "prov", "provinsi/kota"},
    "kabupaten_kota": {"kabupaten/kota", "kab/kota", "kabupaten", "kota", "municipality", "regency"},
    "nasional": {"nasional", "indonesia", "national"},
}

def _norm_token(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())

def _canon_cakupan(x: str) -> str:
    t = _norm_token(x)
    for canon, alset in _CAKUPAN_ALIASES.items():
        if t in alset:
            return canon
    # fuzzy ke “pulau/provinsi/kabupaten_kota/nasional”
    choices = list(_CAKUPAN_ALIASES.keys())
    if _HAVE_RF:
        cand, score, _ = process.extractOne(t, choices, scorer=fuzz.WRatio)
        return cand if score >= 80 else t
    else:
        m = get_close_matches(t, choices, n=1, cutoff=0.8)
        return m[0] if m else t

def _canon_island(name: str) -> str:
    t = _norm_token(name)
    # direct alias
    if t in _ALIAS_TO_CANON:
        return _ALIAS_TO_CANON[t]
    # fuzzy ke daftar pulau
    if _HAVE_RF:
        cand, score, _ = process.extractOne(t, _CANON_ISLANDS, scorer=fuzz.WRatio)
        return cand if score >= 80 else name
    else:
        m = get_close_matches(t, _CANON_ISLANDS, n=1, cutoff=0.8)
        return m[0] if m else name

def _dedup_order(seq: List[str]) -> List[str]:
    seen = set(); out = []
    for x in seq:
        if x not in seen:
            out.append(x); seen.add(x)
    return out

def normalize_geo_in_intent(intent: Dict[str, Any], *, also_clean_query: bool = True) -> Dict[str, Any]:
    """
    Perapihan ejaan-lokal untuk wilayah:
    - Betulkan cakupan ("pulaw"→"pulau", "prov"→"provinsi", dst.)
    - Standardisasi nama pulau ("jowo"/"sumatra"→kanon).
    - Opsi: sekaligus bersihkan query mentah agar konsisten.
    """
    out = dict(intent)

    # 1) Bersihkan query mentah (opsional, ringan)
    if also_clean_query and isinstance(out.get("query"), str):
        q = out["query"]
        q = re.sub(r"\bpulaw\b", "pulau", q, flags=re.I)
        q = re.sub(r"\bjowo\b", "jawa", q, flags=re.I)
        q = re.sub(r"\bsumatra\b", "sumatera", q, flags=re.I)
        out["query"] = q

    w = out.get("wilayah") or {}
    if not isinstance(w, dict):
        return out

    # 2) Cakupan
    cak = w.get("cakupan")
    if isinstance(cak, str):
        w["cakupan"] = _canon_cakupan(cak)

    # 3) Nama wilayah
    names = w.get("nama")
    if names:
        if not isinstance(names, list):
            names = [names]
        fixed = []
        if w.get("cakupan") == "pulau":
            fixed = [_canon_island(n) for n in names]
        else:
            # Untuk cakupan lain (provinsi/kabupaten_kota) bisa tambahkan kamus kanon provinsi/kabupaten di sini.
            # Sementara: kapitalisasi ringan + alias umum jika ada.
            for n in names:
                t = _norm_token(n)
                fixed.append(_ALIAS_TO_CANON.get(t, n.title()))
        w["nama"] = _dedup_order(fixed)

    out["wilayah"] = w
    return out
