#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# File: ./backend/rag/account_retriever.py
#
# Fungsi:
# - Mengambil intent JSON (hasil dari IntentNormalizer).
# - Meng-embed beberapa sub-kueri (per measure) dengan Gemini embedding
#   (task_type=RETRIEVAL_QUERY).
# - Query ke ChromaDB (vector store akun APBD) dan mengembalikan daftar akun
#   paling relevan (level 1/2/3) yang sudah digabung per base-id.
#
# Catatan:
# - ChromaDB berada di: ./backend/rag/chroma_db/
# - Koleksi: "apbd_accounts"
# - Metadata akun mengikuti program embed_apbd.py (kategori, level, kode_unik, jalur, versi, dll).
#
# Cara pakai sebagai modul:
#   from rag.account_retriever import retrieve_accounts
#   intent = normalizer.normalize(query)
#   results = retrieve_accounts(intent)
#
# Cara pakai sebagai CLI (debug/manual):
#   python -m rag.account_retriever --intent-file ./intent_sample.json --k 8
#

import argparse
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Tuple

import chromadb
import numpy as np
from dotenv import load_dotenv
from google import genai
from google.genai import types


# -----------------------------
# Konstanta path & koleksi
# -----------------------------

_THIS_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = str(_THIS_DIR / "chroma_db")
DEFAULT_COLLECTION_NAME = "apbd_accounts"


# -----------------------------
# Embedder untuk kueri RAG akun
# -----------------------------

class GeminiEmbedder:
    """
    Embedder untuk kueri (task_type=RETRIEVAL_QUERY).

    - output_dimensionality boleh None (pakai default model).
    - Jika dimensi != 3072, vektor dinormalisasi agar konsisten dengan cosine.
    """

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-embedding-001",
        output_dimensionality: int = None,
    ):
        self.client = genai.Client(api_key=api_key)
        self.model = model
        self.dim = output_dimensionality

    def embed_query(self, text: str) -> List[float]:
        """
        Meng-embed teks kueri untuk RAG akun.

        Parameter:
        - text: string, biasanya frasa nama measure + hints.

        Return:
        - list float (vektor embedding).
        """
        cfg = types.EmbedContentConfig(
            task_type="RETRIEVAL_QUERY",
            output_dimensionality=self.dim if self.dim else None,
        )
        resp = self.client.models.embed_content(
            model=self.model,
            contents=text,
            config=cfg,
        )
        vec = np.array(resp.embeddings[0].values, dtype=np.float32)
        # Normalisasi jika dimensi bukan 3072 (praktik bagus untuk cosine)
        if self.dim and self.dim != 3072:
            n = np.linalg.norm(vec)
            if n > 0:
                vec = vec / n
        return vec.tolist()


# -----------------------------
# Utilitas Chroma & grouping
# -----------------------------

def ensure_collection(db_path: str, name: str):
    """
    Mengambil/membuat koleksi Chroma persistent dengan metrik cosine.

    Parameter:
    - db_path: path direktori DB (persistent)
    - name: nama koleksi (mis. "apbd_accounts")
    """
    client_db = chromadb.PersistentClient(path=db_path)
    return client_db.get_or_create_collection(name=name, metadata={"hnsw:space": "cosine"})


def group_by_base_id(
    ids: List[str],
    metas: List[Dict[str, Any]],
    docs: List[str],
    dists: List[float],
) -> List[Tuple[str, Dict[str, Any], str, float]]:
    """
    Gabungkan hasil multi-segmen ke base-id yang sama.

    - Input: daftar hasil (id bisa mengandung '#1', '#2', ...).
    - Output: satu hasil terbaik per base-id (jarak paling kecil).

    base-id:
    - Format: "APBD:{versi}:{kode_unik}" tanpa suffix segmen.
    """
    best: Dict[str, Tuple[str, Dict[str, Any], str, float]] = {}
    for i, _id in enumerate(ids):
        base = _id.split("#", 1)[0]
        tup = (_id, metas[i], docs[i], dists[i])
        if base not in best or dists[i] < best[base][3]:
            best[base] = tup
    return sorted(best.values(), key=lambda x: x[3])


# -----------------------------
# Deteksi kategori dari teks / measures
# -----------------------------

def _detect_kategori_from_text(text: str) -> str:
    """
    Heuristik sederhana untuk mendeteksi kategori dari teks bebas.

    Return:
    - "Pendapatan" | "Belanja" | "Pembiayaan" | ""
    """
    s = (text or "").lower()
    if any(w in s for w in ["belanja", "btt", "subsidi", "hibah", "bansos", "modal", "barang", "pegawai", "bunga"]):
        return "Belanja"
    if any(w in s for w in ["silpa", "pinjaman", "pembiayaan", "penyertaan modal", "cicilan", "utang"]):
        return "Pembiayaan"
    if any(w in s for w in ["pendapatan", "pad", "pajak", "retribusi", "transfer", "dividen", "bagian laba"]):
        return "Pendapatan"
    return ""


def _kategori_from_measure_type(measure_type: str) -> str:
    mt = (measure_type or "").strip().lower()
    if mt == "pendapatan":
        return "Pendapatan"
    if mt == "belanja":
        return "Belanja"
    if mt == "pembiayaan":
        return "Pembiayaan"
    return ""


def infer_kategori_for_retrieval(intent: Dict[str, Any]) -> str:
    """
    Versi lama (fallback) untuk menentukan filter metadata 'kategori':

    1) Dari measure_type (jika semua konsisten → satu kategori).
    2) Jika gagal, dari retrieval_embedding_text + retrieval_hint.
    """
    measures = intent.get("measures") or []
    types = set()
    for m in measures:
        if not isinstance(m, dict):
            continue
        kat = _kategori_from_measure_type(m.get("measure_type"))
        if kat:
            types.add(kat)

    if len(types) == 1:
        return types.pop()

    ret_text = str(intent.get("retrieval_embedding_text") or "")
    ret_hint = str(intent.get("retrieval_hint") or "")
    kat = _detect_kategori_from_text(ret_text + " " + ret_hint)
    return kat or ""


# -----------------------------
# Bangun sub-kueri per measure
# -----------------------------

def _uniq(seq: List[str]) -> List[str]:
    seen = set()
    out: List[str] = []
    for s in seq:
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out


def _build_measure_subqueries(intent: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Membuat daftar sub-kueri RAG per measure.

    Output:
    [
      {
        "label": "Belanja Pegawai",
        "text": "belanja pegawai; belanja pegawai tidak langsung",
        "kategori": "Belanja",
      },
      {
        "label": "PAD",
        "text": "PAD; Pendapatan Asli Daerah",
        "kategori": "Pendapatan",
      },
      ...
    ]

    Jika tidak ada measures yang bisa dipakai, mengembalikan [].
    """
    measures = intent.get("measures") or []
    subqueries: List[Dict[str, Any]] = []

    for m in measures:
        if not isinstance(m, dict):
            continue

        name = (m.get("name") or "").strip()
        hints = m.get("account_hints") or []

        tokens: List[str] = []
        if name:
            tokens.append(name)

        for h in hints:
            if isinstance(h, str):
                h = h.strip()
                if h:
                    tokens.append(h)

        tokens = _uniq([t for t in tokens if t])

        if not tokens:
            # Jika measure ini tidak punya nama/hints sama sekali, lewati.
            continue

        text = "; ".join(tokens)
        kategori = _kategori_from_measure_type(m.get("measure_type"))
        if not kategori:
            # fallback lemah: coba deteksi dari teks measure itu sendiri
            kategori = _detect_kategori_from_text(text)

        subqueries.append(
            {
                "label": name or tokens[0],
                "text": text,
                "kategori": kategori,  # boleh "" → tanpa filter kategori
            }
        )

    return subqueries


# -----------------------------
# Fungsi utama untuk orchestrator
# -----------------------------

def retrieve_accounts(
    intent: Dict[str, Any],
    db_path: str = DEFAULT_DB_PATH,
    collection_name: str = DEFAULT_COLLECTION_NAME,
    model_name: str = "gemini-embedding-001",
    output_dimensionality: int = None,
    top_k: int = 8,
) -> List[Dict[str, Any]]:
    """
    Melakukan retrieval akun APBD dari Chroma berdasarkan intent JSON.

    Perubahan penting:
    - Jika intent berisi banyak measures, akan dilakukan beberapa RAG:
      satu sub-kueri per measure, dengan kategori per-measure.
    - Kalau intent tidak punya measures yang layak dipakai, fallback ke
      perilaku lama: satu kueri dari intent['retrieval_embedding_text'].

    Return:
    - List[dict] hasil gabungan per base-id:
      {
        "base_id": "APBD:2025:511",
        "raw_id": "APBD:2025:511#1",
        "distance": float,
        "kode_unik": str,
        "kategori": str,
        "level": str,
        "versi": str,
        "jalur": str,
        "document": str,
        "metadata": {...}
      }
    """
    load_dotenv()
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY / GEMINI_API_KEY tidak ditemukan di environment/.env.")

    coll = ensure_collection(db_path=db_path, name=collection_name)
    embedder = GeminiEmbedder(
        api_key=api_key,
        model=model_name,
        output_dimensionality=output_dimensionality,
    )

    # --- Strategi baru: coba per-measure dulu ---
    subqueries = _build_measure_subqueries(intent)

    # Kalau tidak ada measure yang bisa dipakai, fallback ke satu kueri lama.
    use_single_fallback = len(subqueries) == 0

    all_ids: List[str] = []
    all_metas: List[Dict[str, Any]] = []
    all_docs: List[str] = []
    all_dists: List[float] = []

    if not use_single_fallback:
        # Multi-measure retrieval:
        # untuk tiap measure → 1 embedding, 1 query ke Chroma (dengan kategori per-measure).
        for sq in subqueries:
            text = sq["text"]
            kategori = sq.get("kategori") or ""

            where: Dict[str, Any] = {}
            if kategori:
                where["kategori"] = kategori

            qvec = embedder.embed_query(text)

            res = coll.query(
                query_embeddings=[qvec],
                n_results=top_k,          # per-measure; nanti digabung & di-group
                where=where or None,
                include=["documents", "metadatas", "distances"],
            )

            ids = res.get("ids", [[]])[0]
            dists = res.get("distances", [[]])[0]
            docs = res.get("documents", [[]])[0]
            metas = res.get("metadatas", [[]])[0]

            for i, _id in enumerate(ids):
                all_ids.append(_id)
                all_docs.append(docs[i])
                # clone metadata supaya bisa ditambah info tanpa mengubah versi di Chroma
                meta = dict(metas[i] or {})
                # optional: tandai ini hasil untuk measure tertentu (membantu LLM selector)
                meta.setdefault("intent_measures", [])
                meta["intent_measures"].append(
                    {
                        "label": sq.get("label"),
                        "kategori_infer": kategori,
                    }
                )
                all_metas.append(meta)
                all_dists.append(float(dists[i]))
    else:
        # Fallback lama: satu kueri dari retrieval_embedding_text
        retrieval_text = str(intent.get("retrieval_embedding_text") or "").strip()
        if not retrieval_text:
            raise ValueError("intent['retrieval_embedding_text'] kosong; tidak bisa melakukan RAG akun.")

        where: Dict[str, Any] = {}
        kat = infer_kategori_for_retrieval(intent)
        if kat:
            where["kategori"] = kat

        qvec = embedder.embed_query(retrieval_text)
        res = coll.query(
            query_embeddings=[qvec],
            n_results=top_k,
            where=where or None,
            include=["documents", "metadatas", "distances"],
        )

        all_ids = res.get("ids", [[]])[0]
        all_dists = res.get("distances", [[]])[0]
        all_docs = res.get("documents", [[]])[0]
        all_metas = res.get("metadatas", [[]])[0]

    if not all_ids:
        return []

    grouped = group_by_base_id(all_ids, all_metas, all_docs, all_dists)

    results: List[Dict[str, Any]] = []
    for raw_id, meta, doc, dist in grouped:
        base_id = raw_id.split("#", 1)[0]
        results.append(
            {
                "base_id": base_id,
                "raw_id": raw_id,
                "distance": float(dist),
                "kode_unik": meta.get("kode_unik"),
                "kategori": meta.get("kategori"),
                "level": meta.get("level"),
                "versi": meta.get("versi"),
                "jalur": meta.get("jalur"),
                "document": doc,
                "metadata": meta,
            }
        )
    return results


# -----------------------------
# CLI sederhana untuk debugging
# -----------------------------

def _cli():
    """
    CLI/debug tool:

    Contoh:
      python -m rag.account_retriever --intent-file ./intent_sample.json --k 5
    """
    ap = argparse.ArgumentParser(description="Account retriever untuk APBD vector store (berbasis intent JSON).")
    ap.add_argument(
        "--intent-file",
        required=True,
        help="Path ke file JSON yang berisi intent (output IntentNormalizer).",
    )
    ap.add_argument(
        "--db",
        default=DEFAULT_DB_PATH,
        help=f"Path ChromaDB (default: {DEFAULT_DB_PATH})",
    )
    ap.add_argument(
        "--collection",
        default=DEFAULT_COLLECTION_NAME,
        help=f"Nama koleksi Chroma (default: {DEFAULT_COLLECTION_NAME})",
    )
    ap.add_argument(
        "--model",
        default="gemini-embedding-001",
        help="Nama model embedding Gemini (default: gemini-embedding-001)",
    )
    ap.add_argument(
        "--dim",
        type=int,
        default=None,
        help="Dimensi output embedding (opsional; jika None pakai default model).",
    )
    ap.add_argument(
        "--k",
        type=int,
        default=8,
        help="Top-k hasil dari Chroma per sub-kueri (sebelum penggabungan base-id).",
    )
    args = ap.parse_args()

    with open(args.intent_file, "r", encoding="utf-8") as fh:
        intent = json.load(fh)

    results = retrieve_accounts(
        intent=intent,
        db_path=args.db,
        collection_name=args.collection,
        model_name=args.model,
        output_dimensionality=args.dim,
        top_k=args.k,
    )

    if not results:
        print("Tidak ada hasil retrieval (Chroma mengembalikan kosong).")
        return

    print("\n=== Hasil RAG Akun (kelompok per base-id) ===")
    for idx, r in enumerate(results, start=1):
        print(
            f"{idx:>2}. base_id={r['base_id']}  dist={r['distance']:.4f} "
            f"[{r.get('kategori')}] kode={r.get('kode_unik')} lvl={r.get('level')} versi={r.get('versi')}"
        )
        print(f"    jalur : {r.get('jalur')}")
        doc = r.get("document") or ""
        snippet = (doc[:220] + "…") if len(doc) > 220 else doc
        print(f"    doc   : {snippet}\n")


if __name__ == "__main__":
    _cli()
