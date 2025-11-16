# rag_planner.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Orchestrator ringan: terima query bebas ATAU intent JSON, lalu panggil retriever.

- Jika --intent_file diberikan: baca intent JSON & normalisasi ejaan wilayah ringan.
- Jika --query diberikan: buat intent via LLM (parser sederhana), lalu normalisasi.
- Setelah ada intent final -> panggil retriever.retrieve_accounts, cetak {"intent", "retrieval"}.

CLI:
  # pakai intent JSON
  python rag_planner.py --intent_file intent.json --db .rag/chroma_db --collection apbd_accounts --k 12

  # atau pakai query bebas (niatkan: hanya parser intent + retriever; belum ada planning/generator)
  python rag_planner.py --query "Bandingkan tren belanja ..." --db .rag/chroma_db --collection apbd_accounts
"""

import os, sys, re, json
import intent_extractor
from typing import Dict, Any, List
from dotenv import load_dotenv
from google import genai
from google.genai import types
from importlib import import_module

# ----------------------- normalizer geo ringan -----------------------
_ISLAND_CANON = ["Jawa", "Sumatera", "Kalimantan", "Sulawesi", "Papua", "Maluku", "Bali", "Nusa Tenggara"]
_ALIAS = {
    "jowo": "Jawa", "java": "Jawa",
    "sumatra": "Sumatera", "smtr": "Sumatera",
    "sulaesi": "Sulawesi", "sulawesy": "Sulawesi", "sulawesi": "Sulawesi",
    "borneo": "Kalimantan", "irian": "Papua", "irian jaya": "Papua",
}
def _norm_token(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())

def normalize_geo_in_intent(intent: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(intent)
    # bersihkan query typo umum (non-kritis untuk retrieval akun, tapi rapi)
    if isinstance(out.get("query"), str):
        q = out["query"]
        q = re.sub(r"\bsulaesi\b", "Sulawesi", q, flags=re.I)
        q = re.sub(r"\bsumatra\b", "Sumatera", q, flags=re.I)
        q = re.sub(r"\bjowo\b", "Jawa", q, flags=re.I)
        out["query"] = q

    w = out.get("wilayah") or {}
    if isinstance(w, dict):
        cak = w.get("cakupan")
        names = w.get("nama")
        if names:
            if not isinstance(names, list):
                names = [names]
            fixed: List[str] = []
            for n in names:
                t = _norm_token(n)
                fixed.append(_ALIAS.get(t, n.title()))
            w["nama"] = list(dict.fromkeys(fixed))  # de-dupe keep order
        if isinstance(cak, str):
            t = _norm_token(cak)
            if t in {"pulaw", "pualu"}: w["cakupan"] = "pulau"
        out["wilayah"] = w
    return out

# ----------------------- LLM intent parser minimal -----------------------
INTENT_SYSTEM = (
    "Anda adalah intent parser APBD. Ekstrak atribut dari kueri. "
    "Kembalikan HANYA satu objek JSON tanpa teks lain. Hilangkan field yang tidak tersirat."
)
INTENT_USER_TMPL = """\
KUERI:
{q}

SKEMA (gunakan hanya field yang yakin):
{{
  "query": "{q}",
  "kategori": "Pendapatan|Belanja|Pembiayaan",
  "wilayah": {{
    "cakupan": "nasional|pulau|provinsi|kabupaten_kota",
    "nama": ["..."]
  }},
  "waktu": {{
    "start": "YYYY",
    "end": "YYYY",
    "granularitas": "tahun|bulan|triwulan"
  }},
  "akun": {{
    "hints": ["belanja pegawai", "belanja modal"],
    "level_pref": "auto|1|2|3|total",
    "scope": "single|multi|all_children"
  }},
  "tujuan": {{
    "metrik": "nilai|yoy|pertumbuhan|share|ranking",
    "topk": 3
  }},
  "output": {{
    "explain_selection": true
  }}
}}"""

def _get_client() -> genai.Client:
    load_dotenv()
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY / GEMINI_API_KEY tidak ditemukan.")
    return genai.Client(api_key=api_key, http_options={"api_version": "v1"})

def _parse_json_loose(text: str) -> Dict[str, Any]:
    try:
        return json.loads(text)
    except Exception:
        a, b = text.find("{"), text.rfind("}")
        if a != -1 and b != -1 and b > a:
            try:
                return json.loads(text[a:b+1])
            except Exception:
                pass
    return {"_raw_text": text}

def make_intent_from_query(q: str) -> Dict[str, Any]:
    client = _get_client()
    merged = f"[SYSTEM]\n{INTENT_SYSTEM}\n\n[USER]\n{INTENT_USER_TMPL.format(q=q)}\n\n[RESPONSE FORMAT]\nReturn only a single valid JSON object."
    cfg = types.GenerateContentConfig(temperature=0.2)
    resp = client.models.generate_content(model="models/gemini-2.0-flash-lite", contents=merged, config=cfg)
    intent = _parse_json_loose(resp.text)
    # defaults ringan
    intent.setdefault("query", q)
    intent.setdefault("akun", {})
    if not intent.get("waktu"): intent["waktu"] = {"granularitas": "tahun"}
    if "akun_hint" in intent and "hints" not in (intent.get("akun") or {}):
        intent.setdefault("akun", {})["hints"] = intent["akun_hint"]
    return intent

# ----------------------- orchestrator -----------------------
def run_orchestrate(intent: Dict[str, Any], db_path: str, collection: str, k: int):
    retriever = import_module("retriever")
    ret = retriever.retrieve_accounts(intent, db_path, collection, k=k)
    return {"intent": intent, "retrieval": ret}

# ----------------------- CLI -----------------------
if __name__ == "__main__":
    q = "Bandingkan tren belanja pegawai di jawa, sumatera, sulaesi 2019-2024, tampilkan share per tahun dan top-3 provinsi berdasarkan share belanja modal 2023."

    import argparse
    ap = argparse.ArgumentParser(description="Orchestrator: intent (+normalisasi) -> retriever")
    ap.add_argument("--intent_file", default="", help="Path JSON intent (atau '-' untuk stdin)")
    ap.add_argument("--query", default=q, help="Query bebas untuk diparse jadi intent")
    ap.add_argument("--db", default="./chroma_db", help="Path ChromaDB (persistent)")
    ap.add_argument("--collection", default="apbd_accounts", help="Nama koleksi Chroma")
    ap.add_argument("--k", type=int, default=12)
    args = ap.parse_args()
    
    if args.intent_file:
        if args.intent_file == "-":
            intent = json.loads(sys.stdin.read())
        else:
            with open(args.intent_file, "r", encoding="utf-8") as f:
                intent = json.loads(f.read())
    elif args.query:
        # intent = intent_extractor.make_intent(args.query)
        intent = intent_extractor.make_intent(q)
        print(json.dumps(intent, ensure_ascii=False, indent=2))
    else:
        print("Berikan --intent_file atau --query.", file=sys.stderr)
        sys.exit(1)

    out = run_orchestrate(intent, args.db, args.collection, k=args.k)
    print(json.dumps(out, ensure_ascii=False, indent=2))
