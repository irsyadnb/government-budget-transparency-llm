#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# File: ./backend/rag/account_retriever.py
#
# Fungsi:
# - Mengambil intent JSON (hasil dari IntentNormalizer).
# - Meng-embed field intent["retrieval_embedding_text"] dengan Gemini embedding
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
#   intents = normalizer.normalize(query)
#   results = retrieve_accounts(intent)
#
# Cara pakai sebagai CLI (debug/manual):
#   python -m rag.account_retriever --intent-file ./intent_sample.json --k 8
#
# Prasyarat:
#   pip install -U "google-genai>=1.0.0" "chromadb>=0.5.5" python-dotenv numpy
#   dan set:
#     GOOGLE_API_KEY=...   # atau GEMINI_API_KEY=...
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

# Lokasi default DB: ./backend/rag/chroma_db (relatif terhadap file ini)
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

    def __init__(self, api_key: str, model: str = "gemini-embedding-001", output_dimensionality: int = None):
        self.client = genai.Client(api_key=api_key)
        self.model = model
        self.dim = output_dimensionality

    def embed_query(self, text: str) -> List[float]:
        """
        Meng-embed teks kueri untuk RAG akun.

        Parameter:
        - text: string, biasanya intent["retrieval_embedding_text"].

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

    - Input: daftar hasil (id bisa mengandung '#1', '#2', ...)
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
    # Urut berdasarkan distance (kecil = lebih mirip)
    return sorted(best.values(), key=lambda x: x[3])


# -----------------------------
# Deteksi kategori dari intent
# -----------------------------

def _detect_kategori_from_text(text: str) -> str:
    """
    Heuristik sederhana seperti di query_apbd.py,
    tetapi diterapkan pada retrieval_embedding_text / retrieval_hint.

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


def _detect_kategori_from_measures(intent: Dict[str, Any]) -> str:
    """
    Mencoba menentukan kategori (Pendapatan/Belanja/Pembiayaan)
    dari intent["measures"][*]["measure_type"].

    Jika semua measure_type konsisten (hanya 1 jenis yang dominan),
    gunakan itu. Jika bercampur atau kosong → kembalikan "".
    """
    measures = intent.get("measures") or []
    types = set()
    for m in measures:
        if not isinstance(m, dict):
            continue
        t = (m.get("measure_type") or "").strip().lower()
        if not t:
            continue
        # Hanya ambil tiga jenis utama
        if t in {"pendapatan", "belanja", "pembiayaan"}:
            types.add(t)
    if len(types) == 1:
        t = types.pop()
        if t == "pendapatan":
            return "Pendapatan"
        if t == "belanja":
            return "Belanja"
        if t == "pembiayaan":
            return "Pembiayaan"
    return ""


def infer_kategori_for_retrieval(intent: Dict[str, Any]) -> str:
    """
    Strategi gabungan untuk menentukan filter metadata 'kategori' di Chroma:

    1) Coba dari measure_type (jika konsisten) → paling kuat.
    2) Kalau gagal, lihat retrieval_embedding_text + retrieval_hint.
    3) Jika masih tidak jelas → return "" (tanpa filter kategori).
    """
    # 1) Dari measure_type
    kat = _detect_kategori_from_measures(intent)
    if kat:
        return kat

    # 2) Dari teks retrieval
    ret_text = str(intent.get("retrieval_embedding_text") or "")
    ret_hint = str(intent.get("retrieval_hint") or "")
    kat = _detect_kategori_from_text(ret_text + " " + ret_hint)
    return kat or ""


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

    Parameter:
    - intent: dict, output IntentNormalizer (harus berisi retrieval_embedding_text).
    - db_path: path direktori ChromaDB (default: ./backend/rag/chroma_db).
    - collection_name: nama koleksi (default: "apbd_accounts").
    - model_name: model embedding Gemini (default: "gemini-embedding-001").
    - output_dimensionality: dimensi output embedding (boleh None).
    - top_k: jumlah hasil awal dari Chroma.

    Return:
    - List[dict] hasil gabungan per base-id, masing-masing berisi:
      {
        "base_id": "APBD:2025:511",
        "raw_id": "APBD:2025:511#1" (bisa None kalau tanpa segmen),
        "distance": float,
        "kode_unik": str,
        "kategori": str,
        "level": str,
        "versi": str,
        "jalur": str,
        "document": str,        # teks augmented yang di-embed
        "metadata": {...}       # metadata lengkap dari Chroma
      }
    """
    # Ambil API key dari environment / .env
    load_dotenv()
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY / GEMINI_API_KEY tidak ditemukan di environment/.env.")

    # Ambil retrieval_embedding_text dari intent
    retrieval_text = str(intent.get("retrieval_embedding_text") or "").strip()
    if not retrieval_text:
        raise ValueError("intent['retrieval_embedding_text'] kosong; tidak bisa melakukan RAG akun.")

    # Siapkan koneksi Chroma & embedder
    coll = ensure_collection(db_path=db_path, name=collection_name)
    embedder = GeminiEmbedder(api_key=api_key, model=model_name, output_dimensionality=output_dimensionality)

    # Tentukan filter kategori (opsional) dari intent
    where: Dict[str, Any] = {}
    kat = infer_kategori_for_retrieval(intent)
    if kat:
        # metadata 'kategori' di Chroma diisi oleh embed_apbd.py (Pendapatan/Belanja/Pembiayaan)
        where["kategori"] = kat

    # Embed kueri untuk RAG akun (RETRIEVAL_QUERY)
    qvec = embedder.embed_query(retrieval_text)

    # Query ke Chroma
    res = coll.query(
        query_embeddings=[qvec],
        n_results=top_k,
        where=where or None,
        include=["documents", "metadatas", "distances"],
    )

    ids = res.get("ids", [[]])[0]
    dists = res.get("distances", [[]])[0]
    docs = res.get("documents", [[]])[0]
    metas = res.get("metadatas", [[]])[0]

    if not ids:
        return []

    grouped = group_by_base_id(ids, metas, docs, dists)

    # Konversi ke bentuk dict yang lebih bersih untuk dipakai LLM pemilih akun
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
        help="Top-k hasil dari Chroma sebelum penggabungan base-id.",
    )
    args = ap.parse_args()

    # Baca intent dari file JSON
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
