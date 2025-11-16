# query_apbd.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Program: Query ChromaDB untuk memetakan istilah pengguna → akun APBD.

APA YANG DILAKUKAN:
1) Embed kueri pengguna dengan Gemini (task_type=RETRIEVAL_QUERY).
2) (Opsional) Router kategori cepat (Belanja/Pendapatan/Pembiayaan) untuk filter metadata.
3) Query ke Chroma (cosine) ambil top-k hasil beserta metadata & dokumen.
4) Gabungkan hasil multi-segmen (#1/#2) ke base id yang sama (APBD:{versi}:{kode_unik}).
5) Cetak ranking hasil + jalur hierarki + snippet dokumen.

DEPENDENSI (pip):
  pip install -U "google-genai>=1.0.0" "chromadb>=0.5.5" python-dotenv numpy

ENV:
  GOOGLE_API_KEY=...   # atau GEMINI_API_KEY=...

CONTOH PAKAI:
  python query_apbd.py \
    --db ./chroma_db \
    --collection apbd_accounts \
    --model gemini-embedding-001 \
    --query "dividen BUMD Jawa Barat" \
    --k 5
"""

import os
import sys
import json
import argparse
from typing import List, Dict, Any, Tuple

from dotenv import load_dotenv
import numpy as np
import chromadb

from google import genai
from google.genai import types


def detect_kategori(q: str) -> str:
    """
    Router kategori *sederhana* berbasis kata kunci.
    Tujuannya menurunkan risiko salah akun (mis. 'bunga' di Pendapatan vs Belanja).
    """
    s = q.lower()
    if any(w in s for w in ["belanja", "btt", "subsidi", "hibah", "bansos", "modal", "barang", "pegawai", "bunga"]):
        return "Belanja"
    if any(w in s for w in ["silpa", "pinjaman", "pembiayaan", "penyertaan modal", "cicilan", "utang"]):
        return "Pembiayaan"
    if any(w in s for w in ["pendapatan", "pad", "pajak", "retribusi", "hibah", "transfer", "dividen", "bagian laba"]):
        return "Pendapatan"
    return ""  # tidak diketahui → jangan filter


class GeminiEmbedder:
    """
    Embedder untuk kueri pengguna (task_type=RETRIEVAL_QUERY).
    Normalisasi vektor jika dimensi bukan 3072 agar konsisten dengan cosine.
    """
    def __init__(self, api_key: str, model: str, output_dimensionality: int = None):
        self.client = genai.Client(api_key=api_key)
        self.model = model
        self.dim = output_dimensionality

    def embed_query(self, text: str) -> List[float]:
        cfg = types.EmbedContentConfig(
            task_type="RETRIEVAL_QUERY",
            output_dimensionality=self.dim if self.dim else None
        )
        resp = self.client.models.embed_content(
            model=self.model,
            contents=text,
            config=cfg,
        )
        vec = np.array(resp.embeddings[0].values, dtype=np.float32)
        if self.dim and self.dim != 3072:
            n = np.linalg.norm(vec)
            if n > 0:
                vec = vec / n
        return vec.tolist()


def ensure_collection(db_path: str, name: str):
    """Ambil/buat koleksi Chroma di ruang cosine."""
    client_db = chromadb.PersistentClient(path=db_path)
    return client_db.get_or_create_collection(name=name, metadata={"hnsw:space": "cosine"})


def group_by_base_id(ids: List[str],
                     metas: List[Dict[str, Any]],
                     docs: List[str],
                     dists: List[float]) -> List[Tuple[str, Dict[str, Any], str, float]]:
    """
    Gabungkan hasil multi-segmen ke base-id yang sama.
    - Input: daftar hasil (id bisa mengandung '#1', '#2', ...)
    - Output: satu hasil terbaik per base-id (jarak paling kecil).
    """
    best: Dict[str, Tuple[str, Dict[str, Any], str, float]] = {}
    for i, _id in enumerate(ids):
        base = _id.split("#", 1)[0]  # "APBD:{versi}:{kode_unik}" tanpa suffix segmen
        tup = (_id, metas[i], docs[i], dists[i])
        if base not in best or dists[i] < best[base][3]:
            best[base] = tup
    # Kembalikan daftar hasil terbaik per base-id, urut naik berdasarkan distance
    return sorted(best.values(), key=lambda x: x[3])


def main():
    ap = argparse.ArgumentParser(description="Query APBD vector store untuk memetakan istilah → akun.")
    ap.add_argument("--db", default="./rag/chroma_db", help="Path ChromaDB (persistent)")
    ap.add_argument("--collection", default="apbd_accounts", help="Nama koleksi Chroma")
    ap.add_argument("--model", default="gemini-embedding-001", help="Model embedding Gemini")
    ap.add_argument("--dim", type=int, default=None, help="Dimensi output (jika ≠3072 akan dinormalisasi)")
    ap.add_argument("--query", required=True, help="Kueri bahasa alami pengguna")
    ap.add_argument("--k", type=int, default=8, help="Top-k hasil yang diminta")
    ap.add_argument("--kategori", default="", help="Override kategori filter (Pendapatan|Belanja|Pembiayaan)")
    ap.add_argument("--where", default="", help='JSON filter tambahan untuk metadata Chroma (opsional)')
    args = ap.parse_args()

    # Ambil API key dari .env
    load_dotenv()
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        print("ERROR: GOOGLE_API_KEY / GEMINI_API_KEY tidak ditemukan di .env", file=sys.stderr)
        sys.exit(1)

    # Siapkan koneksi koleksi & embedder
    coll = ensure_collection(args.db, args.collection)
    embedder = GeminiEmbedder(api_key=api_key, model=args.model, output_dimensionality=args.dim)

    # where filter opsional (tambahan selain kategori)
    where: Dict[str, Any] = {}
    if args.where:
        try:
            where = json.loads(args.where)
        except Exception:
            print("Peringatan: --where bukan JSON valid; diabaikan.", file=sys.stderr)

    # Router kategori (bisa di-override oleh argumen)
    kat = args.kategori.strip() or detect_kategori(args.query)
    if kat:
        where["kategori"] = kat

    # Embed kueri (RETRIEVAL_QUERY)
    qvec = embedder.embed_query(args.query)

    # Query ke Chroma (include jarak, dokumen, dan metadata)
    res = coll.query(
        query_embeddings=[qvec],
        n_results=args.k,
        where=where or None,
        include=["documents", "metadatas", "distances"]
    )

    # Unpack hasil Chroma
    ids = res.get("ids", [[]])[0]
    dists = res.get("distances", [[]])[0]
    docs = res.get("documents", [[]])[0]
    metas = res.get("metadatas", [[]])[0]

    # Gabungkan per base-id supaya satu akun tidak tampil berulang dari segmen berbeda
    grouped = group_by_base_id(ids, metas, docs, dists)

    # Tampilkan hasil ringkas
    print("\n=== Hasil (kelompok per akun / base-id) ===")
    for rank, (rid, meta, doc, dist) in enumerate(grouped, start=1):
        base = rid.split("#", 1)[0]
        kode = meta.get("kode_unik", "")
        kategori = meta.get("kategori", "")
        jalur = meta.get("jalur", "")
        versi = meta.get("versi", "")
        seg = meta.get("segment", "")
        print(f"{rank:>2}. id={base}  dist={dist:.4f}  [{kategori}]  kode={kode}  versi={versi}  seg={seg or '-'}")
        print(f"    jalur: {jalur}")
        snippet = (doc[:220] + "…") if len(doc) > 220 else doc
        print(f"    doc  : {snippet}\n")

    if not grouped:
        print("Tidak ada hasil.")


if __name__ == "__main__":
    main()
