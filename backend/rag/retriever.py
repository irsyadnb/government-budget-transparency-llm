# retriever.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Retriever untuk akun APBD (mirip query_apbd.py) yang menerima objek intent JSON.

Fitur:
- Vector search (cosine) via Chroma, embedding Gemini "gemini-embedding-001".
- Collapse multi-segmen: "APBD:{versi}:{kode}#i" -> base-id.
- Fallback: BM25 lokal (filtered by where), lalu BM25 tanpa filter jika tetap kosong.
- Where filter dari intent: kategori (+ level jika eksplisit 1/2/3).

CLI contoh:
  python retriever.py --intent_file intent.json --db .rag/chroma_db --collection apbd_accounts --k 12
  cat intent.json | python retriever.py --db .rag/chroma_db --collection apbd_accounts --k 12
"""

import os, sys, re, json, math
from typing import List, Dict, Any, Tuple
import numpy as np
import chromadb
from dotenv import load_dotenv
from google import genai
from google.genai import types
from google.genai.errors import ClientError

EMB_MODEL = "gemini-embedding-001"

# ----------------------- helpers: client & collection -----------------------
def _get_client() -> genai.Client:
    load_dotenv()
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY / GEMINI_API_KEY tidak ditemukan.")
    return genai.Client(api_key=api_key, http_options={"api_version": "v1"})

def _ensure_collection(db_path: str, name: str):
    cli = chromadb.PersistentClient(path=db_path)
    return cli.get_or_create_collection(name=name, metadata={"hnsw:space": "cosine"})

# ----------------------- embed & grouping -----------------------
def _embed_query(client: genai.Client, text: str, out_dim: int = None) -> List[float]:
    cfg = types.EmbedContentConfig(task_type="RETRIEVAL_QUERY", output_dimensionality=out_dim or None)
    r = client.models.embed_content(model=EMB_MODEL, contents=text, config=cfg)
    v = np.array(r.embeddings[0].values, dtype=np.float32)
    if out_dim and out_dim != 3072:
        n = np.linalg.norm(v)
        if n > 0:
            v = v / n
    return v.tolist()

def _group_by_base_id(ids: List[str],
                      metas: List[Dict[str, Any]],
                      docs: List[str],
                      dists: List[float]) -> List[Tuple[str, Dict[str, Any], str, float]]:
    best: Dict[str, Tuple[str, Dict[str, Any], str, float]] = {}
    for i, _id in enumerate(ids):
        base = _id.split("#", 1)[0]
        tup = (_id, metas[i], docs[i], dists[i])
        if base not in best or dists[i] < best[base][3]:
            best[base] = tup
    return sorted(best.values(), key=lambda x: x[3])

# ----------------------- where builder dari intent -----------------------
def _build_where(intent: Dict[str, Any]) -> Dict[str, Any]:
    where: Dict[str, Any] = {}
    kat = (intent.get("kategori") or "").strip()
    if kat:
        where["kategori"] = kat

    # dukung dua skema: intent["level_pref"] atau intent["akun"]["level_pref"]
    lvl_pref = (intent.get("level_pref")
                or (intent.get("akun") or {}).get("level_pref")
                or "auto")
    if str(lvl_pref).isdigit():
        where["level"] = int(lvl_pref)
    return where

# ----------------------- BM25 fallback (lexical) -----------------------
_TOKEN = re.compile(r"\w+", re.UNICODE)
def _tokenize(s: str) -> List[str]:
    return [t.lower() for t in _TOKEN.findall(s or "") if t]

def _bm25_prepare(corpus_texts: List[str]):
    N = len(corpus_texts)
    df: Dict[str, int] = {}
    tf_list: List[Dict[str, int]] = []
    lens: List[int] = []
    for doc in corpus_texts:
        toks = _tokenize(doc)
        lens.append(len(toks))
        tf: Dict[str, int] = {}
        seen = set()
        for t in toks:
            tf[t] = tf.get(t, 0) + 1
            if t not in seen:
                df[t] = df.get(t, 0) + 1
                seen.add(t)
        tf_list.append(tf)
    avgdl = (sum(lens) / N) if N > 0 else 0.0
    idf: Dict[str, float] = {}
    for t, dfi in df.items():
        idf[t] = math.log((N - dfi + 0.5) / (dfi + 0.5) + 1.0)
    return {"tf_list": tf_list, "idf": idf, "lens": lens, "avgdl": avgdl, "N": N}

def _bm25_score(query: str, prep: Dict[str, Any], k1: float = 1.5, b: float = 0.75) -> List[float]:
    qtokens = _tokenize(query)
    idf = prep["idf"]; tf_list = prep["tf_list"]; lens = prep["lens"]; avgdl = prep["avgdl"]
    scores: List[float] = []
    for i, tf in enumerate(tf_list):
        score = 0.0
        dl = lens[i] if lens else 0
        for q in qtokens:
            f = tf.get(q, 0)
            if f == 0: 
                continue
            w = idf.get(q, 0.0)
            denom = f + k1 * (1 - b + b * (dl / avgdl if avgdl > 0 else 0.0))
            score += w * (f * (k1 + 1)) / (denom if denom != 0 else 1.0)
        scores.append(score)
    return scores

def _fetch_all_docs(col, where: Dict[str, Any], batch: int = 1000):
    offset = 0
    all_ids, all_docs, all_metas = [], [], []
    while True:
        res = col.get(
            where=where or None,
            include=["metadatas", "documents"],
            limit=batch,
            offset=offset,
        )
        ids = res.get("ids", [])
        if not ids:
            break
        all_ids.extend(ids)
        all_docs.extend(res.get("documents", []))
        all_metas.extend(res.get("metadatas", []))
        if len(ids) < batch:
            break
        offset += batch
    return all_ids, all_docs, all_metas

def _lexical_retrieve(qtext: str, col, k: int, where: Dict[str, Any]) -> Dict[str, Any]:
    ids, docs, metas = _fetch_all_docs(col, where)
    if not ids:
        return {"where_used": where, "top_k": []}

    prep = _bm25_prepare(docs)
    scores = _bm25_score(qtext, prep)

    pairs = list(enumerate(scores))
    pairs.sort(key=lambda x: -x[1])
    best: Dict[str, Tuple[int, float]] = {}
    for idx, sc in pairs:
        rid = ids[idx]
        base = rid.split("#", 1)[0]
        if (base not in best) or (sc > best[base][1]):
            best[base] = (idx, sc)

    if not best:
        return {"where_used": where, "top_k": []}

    max_sc = max(s for (_, s) in best.values()) or 1e-9
    rows = []
    for base, (idx, sc) in best.items():
        meta = metas[idx] or {}
        doc  = docs[idx] or ""
        sim  = float(sc / max_sc)
        lvl = int(meta.get("level", 0)) if str(meta.get("level", "")).isdigit() else meta.get("level", 0)
        rows.append({
            "id": base,
            "score": round(sim, 6),
            "similarity": round(sim, 6),
            "matched_terms": [],
            "kode_unik": meta.get("kode_unik", ""),
            "kategori": meta.get("kategori", ""),
            "level": lvl,
            "versi": meta.get("versi", ""),
            "jalur": meta.get("jalur", ""),
            "doc_snippet": (doc[:220] + "…") if len(doc) > 220 else doc,
        })
    rows.sort(key=lambda r: -r["score"])
    return {"where_used": where, "top_k": rows[:k]}

# ----------------------- API utama -----------------------
def retrieve_accounts(intent: Dict[str, Any], db_path: str, collection: str, k: int = 12) -> Dict[str, Any]:
    """
    Input: intent JSON dengan kunci minimal:
      - intent["query"] : string
      - intent["kategori"] : optional (Pendapatan|Belanja|Pembiayaan)
      - intent["akun"]["hints"] : optional list[str]
      - intent["level_pref"] atau intent["akun"]["level_pref"] : optional ("1"/"2"/"3"/"auto"/"total")

    Output:
      {"where_used": {...}, "top_k": [ {id, score, similarity, kode_unik, kategori, level, versi, jalur, doc_snippet}, ... ]}
    """
    col   = _ensure_collection(db_path, collection)
    where = _build_where(intent)

    qtext = (intent.get("query") or "").strip()
    hints = (intent.get("akun") or {}).get("hints") or intent.get("akun_hint") or []
    if hints:
        qtext = f"{qtext}\nHINT: " + "; ".join(hints)

    # 1) Vector path
    try:
        client = _get_client()
        qvec = _embed_query(client, qtext)
        res = col.query(
            query_embeddings=[qvec],
            n_results=k,
            where=where or None,
            include=["documents", "metadatas", "distances"],
        )
        ids   = res.get("ids", [[]])[0]
        dists = res.get("distances", [[]])[0]
        docs  = res.get("documents", [[]])[0]
        metas = res.get("metadatas", [[]])[0]

        grouped = _group_by_base_id(ids, metas, docs, dists)
        if grouped:
            rows = []
            for (_rid, meta, doc, dist) in grouped[:k]:
                base = _rid.split("#", 1)[0]
                sim  = 1.0 - float(dist)
                lvl = int(meta.get("level", 0)) if str(meta.get("level", "")).isdigit() else meta.get("level", 0)
                rows.append({
                    "id": base,
                    "score": round(sim, 6),
                    "similarity": round(sim, 6),
                    "matched_terms": [],
                    "kode_unik": meta.get("kode_unik", ""),
                    "kategori": meta.get("kategori", ""),
                    "level": lvl,
                    "versi": meta.get("versi", ""),
                    "jalur": meta.get("jalur", ""),
                    "doc_snippet": (doc[:220] + "…") if len(doc) > 220 else doc,
                })
            rows.sort(key=lambda r: -r["score"])
            return {"where_used": where, "top_k": rows[:k]}
    except ClientError:
        pass
    except Exception:
        pass

    # 2) BM25 with filter
    bm = _lexical_retrieve(qtext, col, k, where)
    if bm["top_k"]:
        return bm

    # 3) BM25 no filter
    if where:
        bm2 = _lexical_retrieve(qtext, col, k, where={})
        if bm2["top_k"]:
            return bm2

    return {"where_used": where, "top_k": []}

# ----------------------- CLI -----------------------
if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Retriever APBD berbasis intent JSON.")
    ap.add_argument("--intent_file", default="", help="Path file JSON intent (gunakan '-' untuk stdin).")
    ap.add_argument("--db", required=True, help="Path ChromaDB persistent")
    ap.add_argument("--collection", required=True, help="Nama koleksi Chroma")
    ap.add_argument("--k", type=int, default=12, help="Top-k")
    args = ap.parse_args()

    if args.intent_file == "-":
        intent = json.loads(sys.stdin.read())
    elif args.intent_file:
        with open(args.intent_file, "r", encoding="utf-8") as f:
            intent = json.loads(f.read())
    else:
        print("Error: --intent_file wajib (atau '-' untuk stdin).", file=sys.stderr)
        sys.exit(1)

    out = retrieve_accounts(intent, args.db, args.collection, k=args.k)
    print(json.dumps(out, ensure_ascii=False, indent=2))
