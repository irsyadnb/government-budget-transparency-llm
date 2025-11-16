# intent_extractor.py
# -*- coding: utf-8 -*-

"""
Fungsi & struktur intent yang fleksibel namun berguna untuk RAG APBD.
- Struktur longgar: semua field opsional; hanya isi yang tersirat dari kueri.
- Robust: ada router fallback berbasis kata kunci bila LLM “blank”.
- Aman lintas-deployment Gemini: tanpa response_schema/systemInstruction; JSON diparse longgar.

ENV:
  GOOGLE_API_KEY=...  (atau GEMINI_API_KEY)
"""

import os, re, json
from typing import Any, Dict, List
from dotenv import load_dotenv
from google import genai
from google.genai import types
import geo_normalizer

# -----------------------------
# 1) Spesifikasi Intent v1 (longgar)
# -----------------------------
INTENT_SPEC = {
    "query": "str (kueri asli, selalu diisi)",
    "kategori": "Pendapatan|Belanja|Pembiayaan (opsional)",
    "wilayah": {
        "cakupan": "nasional|pulau|provinsi|kabupaten_kota (opsional)",
        "nama": "str|[str] (opsional; boleh 1 atau banyak)",
        "kode_bps": "str|[str] (opsional)"
    },
    "waktu": {
        "start": "YYYY|YYYY-MM (opsional)",
        "end": "YYYY|YYYY-MM (opsional)",
        "granularitas": "tahun|bulan|triwulan (opsional; default='tahun' bila waktu terisi)"
    },
    "akun": {
        "hints": "[str] daftar istilah akun (opsional)",
        "level_pref": "auto|1|2|3|total (opsional; default='auto')",
        "scope": "single|multi|all_children (opsional; default='single')"
    },
    "tujuan": {
        "metrik": "nilai|yoy|pertumbuhan|share|ranking (opsional)",
        "compare": "str|[str] (opsional; lawan banding: wilayah/akun)",
        "topk": "int (opsional)",
        "chart": "bar|line|area|pie|table (opsional)"
    },
    "output": {
        "format": "table|series|records|narrative (opsional)",
        "explain_selection": "bool (opsional; default=True)"
    },
    "routing": {
        "sql_needed": "bool (opsional)",
        "vector_search_hint": "str (opsional)"
    },
    "notes": "str (opsional)",
    "confidence": "float 0..1 (opsional)"
}

# -----------------------------
# 2) Klien & util
# -----------------------------
PREFERRED_MODELS = ["gemini-2.0-flash-lite", "gemini-2.5-flash-lite"]

def _get_client() -> genai.Client:
    load_dotenv()
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY / GEMINI_API_KEY tidak ditemukan.")
    return genai.Client(api_key=api_key, http_options={"api_version": "v1"})

def _resolve_model(client: genai.Client, candidates: List[str]) -> str:
    try:
        models = list(client.models.list())
        avail = {m.name: set(getattr(m, "supported_generation_methods", []) or []) for m in models}
        def canon(n: str) -> str: return n if n.startswith("models/") else f"models/{n}"
        for cand in candidates:
            full = canon(cand)
            if full in avail and ("generateContent" in avail[full] or "generate_content" in avail[full]):
                return cand
        for full, methods in avail.items():
            if "generateContent" in methods or "generate_content" in methods:
                return full.split("/", 1)[1]
    except Exception:
        pass
    return candidates[0]

def _parse_json_loose(text: str) -> Dict[str, Any]:
    if not isinstance(text, str):
        return {"_raw_text": str(text)}
    try:
        return json.loads(text)
    except Exception:
        pass
    a, b = text.find("{"), text.rfind("}")
    if a != -1 and b != -1 and b > a:
        try:
            return json.loads(text[a:b+1])
        except Exception:
            pass
    return {"_raw_text": text}

# -----------------------------
# 3) Router fallback (kata kunci)
# -----------------------------
ROUTER_KATEGORI = {
    "Belanja": {"belanja","pegawai","barang","jasa","modal","btt","subsidi","hibah","bansos","bunga"},
    "Pembiayaan": {"silpa","pembiayaan","pinjaman","penyertaan","cicilan","utang"},
    "Pendapatan": {"pendapatan","pad","pajak","retribusi","transfer","dividen","bagian","laba"},
}
AKUN_HINT_VOCAB = {
    "belanja pegawai","belanja barang dan jasa","belanja modal","bunga","hibah","bansos",
    "pajak daerah","retribusi daerah","hasil pengelolaan kekayaan","dividen","bagian laba",
}
SCOPE_MULTI_HINT = re.compile(r"\b(vs|bandingkan|per jenis|daftar|top\s*-\s*\d+|top\s*\d+)\b", re.I)
TOTAL_HINT = re.compile(r"\b(total|seluruh|rekap|komposisi|proporsi)\b", re.I)

def _router_defaults(q: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    low = q.lower()

    # kategori
    for k, words in ROUTER_KATEGORI.items():
        if any(w in low for w in words):
            out["kategori"] = k
            break

    # akun.hints
    hints = sorted({term for term in AKUN_HINT_VOCAB if term in low})
    if hints:
        out.setdefault("akun", {})["hints"] = hints

    # akun.scope & akun.level_pref heuristik ringan
    scope = "multi" if SCOPE_MULTI_HINT.search(low) else "single"
    level_pref = "1" if TOTAL_HINT.search(low) and out.get("kategori") else ("total" if TOTAL_HINT.search(low) else "auto")
    out.setdefault("akun", {})["scope"] = scope
    out.setdefault("akun", {})["level_pref"] = level_pref

    return out

# -----------------------------
# 4) Prompt LLM & normalizer
# -----------------------------
INTENT_SYSTEM = (
    "Anda adalah intent parser APBD. Hasilkan SATU objek JSON sesuai skema longgar. "
    "Isi hanya field yang yakin tersirat dari kueri. Jangan isi string kosong. "
    "Jika ragu, hilangkan fieldnya."
)

INTENT_USER_TMPL = """\
KUERI:
{q}

SKEMA LONGGAR (semua opsional kecuali 'query'):
{{
  "query": "string",
  "kategori": "Pendapatan|Belanja|Pembiayaan",
  "wilayah": {{
    "cakupan": "nasional|pulau|provinsi|kabupaten_kota",
    "nama": "string atau array",
    "kode_bps": "string atau array"
  }},
  "waktu": {{
    "start": "YYYY atau YYYY-MM",
    "end": "YYYY atau YYYY-MM",
    "granularitas": "tahun|bulan|triwulan"
  }},
  "akun": {{
    "hints": ["istilah akun..."],
    "level_pref": "auto|1|2|3|total",
    "scope": "single|multi|all_children"
  }},
  "tujuan": {{
    "metrik": "nilai|yoy|pertumbuhan|share|ranking",
    "compare": "string atau array",
    "topk": 3,
    "chart": "bar|line|area|pie|table"
  }},
  "output": {{
    "format": "table|series|records|narrative",
    "explain_selection": true
  }},
  "routing": {{
    "sql_needed": true,
    "vector_search_hint": "string"
  }},
  "notes": "string",
  "confidence": 0.0
}}

ATURAN:
- Kembalikan HANYA JSON tunggal tanpa teks lain.
- Jangan menebak agresif; lebih baik kosong daripada salah.
- Jika menyebut 'per jenis'/'vs'/top-N → akun.scope='multi'.
- Jika menyebut 'total/rekap/komposisi' → akun.level_pref='1' (jika kategori ada) atau 'total'.
"""

def _llm_intent_json(client: genai.Client, model: str, query: str) -> Dict[str, Any]:
    merged = f"[SYSTEM]\n{INTENT_SYSTEM}\n\n[USER]\n{INTENT_USER_TMPL.format(q=query.strip())}\n\n[RESPONSE FORMAT]\nReturn only a single valid JSON object."
    cfg = types.GenerateContentConfig(temperature=0.2)
    resp = client.models.generate_content(model=model, contents=merged, config=cfg)
    return _parse_json_loose(resp.text)

def _as_list(x):
    if x is None or x == "": return []
    if isinstance(x, list): return x
    return [x]

def _normalize_intent(q: str, intent: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {"query": q}
    # kategori
    if isinstance(intent.get("kategori"), str) and intent["kategori"] in {"Pendapatan","Belanja","Pembiayaan"}:
        out["kategori"] = intent["kategori"]

    # wilayah
    w = intent.get("wilayah") or {}
    if isinstance(w, dict):
        w_out = {}
        if w.get("cakupan") in {"nasional","pulau","provinsi","kabupaten_kota"}:
            w_out["cakupan"] = w["cakupan"]
        if w.get("nama"): w_out["nama"] = _as_list(w.get("nama"))
        if w.get("kode_bps"): w_out["kode_bps"] = _as_list(w.get("kode_bps"))
        if w_out: out["wilayah"] = w_out

    # waktu
    t = intent.get("waktu") or {}
    if isinstance(t, dict):
        t_out = {}
        if isinstance(t.get("start"), str): t_out["start"] = t["start"]
        if isinstance(t.get("end"), str): t_out["end"] = t["end"]
        gran = t.get("granularitas")
        if gran in {"tahun","bulan","triwulan"}: t_out["granularitas"] = gran
        elif t_out: t_out["granularitas"] = "tahun"  # default bila waktu ada
        if t_out: out["waktu"] = t_out

    # akun
    a = intent.get("akun") or {}
    a_out = {}
    if a.get("hints"): a_out["hints"] = [str(s) for s in _as_list(a.get("hints")) if str(s).strip()]
    lp = a.get("level_pref") or "auto"
    if lp in {"auto","1","2","3","total"}: a_out["level_pref"] = lp
    else: a_out["level_pref"] = "auto"
    sc = a.get("scope") or "single"
    a_out["scope"] = sc if sc in {"single","multi","all_children"} else "single"
    if a_out: out["akun"] = a_out

    # tujuan
    g = intent.get("tujuan") or {}
    g_out = {}
    if g.get("metrik") in {"nilai","yoy","pertumbuhan","share","ranking"}: g_out["metrik"] = g["metrik"]
    if g.get("compare"): g_out["compare"] = _as_list(g.get("compare"))
    if isinstance(g.get("topk"), int): g_out["topk"] = g["topk"]
    if g.get("chart") in {"bar","line","area","pie","table"}: g_out["chart"] = g["chart"]
    if g_out: out["tujuan"] = g_out

    # output
    o = intent.get("output") or {}
    o_out = {}
    if o.get("format") in {"table","series","records","narrative"}: o_out["format"] = o["format"]
    o_out["explain_selection"] = bool(o.get("explain_selection", True))
    if o_out: out["output"] = o_out

    # routing
    r = intent.get("routing") or {}
    r_out = {}
    if "sql_needed" in r: r_out["sql_needed"] = bool(r["sql_needed"])
    if r.get("vector_search_hint"): r_out["vector_search_hint"] = str(r["vector_search_hint"])
    if r_out: out["routing"] = r_out

    # notes & confidence
    if intent.get("notes"): out["notes"] = str(intent["notes"])
    if isinstance(intent.get("confidence"), (int, float)):
        c = float(intent["confidence"]); out["confidence"] = max(0.0, min(1.0, c))

    return out

# -----------------------------
# 5) API utama: buat intent
# -----------------------------
def make_intent(user_query: str) -> Dict[str, Any]:
    """
    Ekstrak intent longgar dari kueri.
    - Coba LLM → parse JSON longgar → normalisasi.
    - Tambah router fallback jika sebagian field kosong.
    """
    client = _get_client()
    model = _resolve_model(client, PREFERRED_MODELS)

    intent_raw = _llm_intent_json(client, model, user_query)
    intent_norm = _normalize_intent(user_query, intent_raw)

    # Router fallback untuk melengkapi yang kosong/minim
    back = _router_defaults(user_query)

    # kategori
    if "kategori" not in intent_norm and "kategori" in back:
        intent_norm["kategori"] = back["kategori"]

    # akun.* defaults
    intent_norm.setdefault("akun", {})
    if "hints" not in intent_norm["akun"] and back.get("akun", {}).get("hints"):
        intent_norm["akun"]["hints"] = back["akun"]["hints"]
    if "scope" not in intent_norm["akun"] and back.get("akun", {}).get("scope"):
        intent_norm["akun"]["scope"] = back["akun"]["scope"]
    if "level_pref" not in intent_norm["akun"] and back.get("akun", {}).get("level_pref"):
        intent_norm["akun"]["level_pref"] = back["akun"]["level_pref"]

    # output.explain_selection default
    intent_norm.setdefault("output", {"explain_selection": True})
    if "explain_selection" not in intent_norm["output"]:
        intent_norm["output"]["explain_selection"] = True

    return geo_normalizer.normalize_geo_in_intent(intent_norm, also_clean_query=True)


# -----------------------------
# 6) Contoh pakai (unit smoke-test manual)
# -----------------------------
if __name__ == "__main__":
    q = "Bandingkan tren belanja pegawai di jowo, sumatra, sulaesi 2019-2024, tampilkan share per tahun dan top-3 provinsi berdasarkan share belanja modal 2023."
    intent = make_intent(q)