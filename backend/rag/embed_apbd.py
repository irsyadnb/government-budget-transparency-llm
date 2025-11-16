# embed_apbd.py
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Program: Embed dokumen akun APBD ke ChromaDB menggunakan Gemini Embeddings.

APA YANG DILAKUKAN:
1) Baca semua file Markdown (.md) berisi front-matter YAML + blok "augmented text".
2) Ambil metadata penting (kategori, level, kode_unik, jalur hierarki, dll).
3) Ambil "augmented block" (teks setelah delimiter '-----') sebagai bahan embedding.
4) Validasi nilai front-matter (kategori/level/kode_unik) agar data bersih.
5) Hitung checksum (YAML + augmented text) → skip re-embed jika tidak berubah.
6) (Opsional) Auto-segmen jika teks terlalu panjang → beberapa vektor untuk satu akun.
7) Panggil Gemini Embeddings (task_type=RETRIEVAL_DOCUMENT), normalisasi jika dimensi ≠ 3072.
8) Simpan ke Chroma (persistent) dengan ID berversi:  APBD:{versi}:{kode_unik}[#segmen]
   - documents = teks augmented
   - embeddings = vektor
   - metadatas = metadata datar (flat) agar mudah difilter

DEPENDENSI (pip):
  pip install -U "google-genai>=1.0.0" "chromadb>=0.5.5" pyyaml python-dotenv tqdm numpy

ENV:
  GOOGLE_API_KEY=...   # atau GEMINI_API_KEY=...

CONTOH PAKAI:
  python embed_apbd.py \
    --src account_definition \
    --db ./chroma_db \
    --collection apbd_accounts \
    --model gemini-embedding-001 \
    --default-versi 2025 \
    --dim 1536 \
    --max-chars 8000
"""

import os
import re
import sys
import json
import yaml
import argparse
import hashlib
from typing import Tuple, Dict, Any, Optional, List

from dotenv import load_dotenv
from tqdm import tqdm
import numpy as np
import chromadb

from google import genai
from google.genai import types

# -----------------------------
# REGEX untuk split bagian file
# -----------------------------

# baris '---' untuk deteksi front-matter YAML
FM_LINE  = re.compile(r"(?m)^\s*---\s*$")
# baris '-----' sebagai delimiter antara isi markdown & augmented block
SEP_LINE = re.compile(r"(?m)^\s*-{5,}\s*$")

# Nilai yang diperbolehkan untuk validasi cepat
KAT_OK = {"Pendapatan", "Belanja", "Pembiayaan"}
LVL_OK = {"1", "2", "3"}


def split_front_matter(text: str) -> Tuple[Optional[str], str]:
    """
    Memisahkan front-matter YAML dan sisa isi markdown.

    Return:
      (yaml_text, rest_text)
      - yaml_text = None jika tidak ditemukan front-matter.
    """
    m_start = FM_LINE.search(text)
    if not m_start:
        return None, text
    m_end = FM_LINE.search(text, m_start.end())
    if not m_end:
        return None, text
    yaml_text = text[m_start.end():m_end.start()].strip()
    rest = text[m_end.end():].lstrip()
    return yaml_text, rest


def split_augmented_block(rest_text: str) -> Tuple[str, str]:
    """
    Memisahkan isi markdown dan "augmented block" dengan delimiter '-----'.

    Return:
      (markdown_before, chunk_to_embed)
      - Jika delimiter tidak ada, fallback keduanya = rest_text (embed keseluruhan).
      - Jika ada delimiter ganda di akhir, trailing delimiter dihapus dari chunk.
    """
    m = SEP_LINE.search(rest_text)
    if not m:
        rt = rest_text.strip()
        return rt, rt
    before = rest_text[: m.start()].strip()
    chunk = rest_text[m.end():].strip()
    # Hapus delimiter trailing jika ada lagi di akhir file
    m_tail = SEP_LINE.search(chunk)
    if m_tail and m_tail.end() == len(chunk):
        chunk = chunk[: m_tail.start()].strip()
    return before, chunk


def to_list(val) -> List[str]:
    """Pastikan nilai list string bersih untuk metadata (alias/singkatan)."""
    if not val:
        return []
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    return [str(val).strip()]


def build_jalur(h: Dict[str, Any]) -> str:
    """
    Bentuk jalur hierarki yang readable:
      "4 Pendapatan › 41 PAD › 413 Hasil Pengelolaan ..."
    """
    l1 = f"{str(h.get('l1_kode') or '').strip()} {str(h.get('l1_nama') or '').strip()}".strip()
    l2 = f"{str(h.get('l2_kode') or '').strip()} {str(h.get('l2_nama') or '').strip()}".strip()
    l3 = f"{str(h.get('l3_kode') or '').strip()} {str(h.get('l3_nama') or '').strip()}".strip()
    segs = [s for s in (l1, l2, l3) if s]
    return " › ".join(segs)


def load_yaml_safe(yaml_text: Optional[str]) -> Dict[str, Any]:
    """Parse YAML secara aman; jika gagal, kembalikan dict kosong."""
    if not yaml_text:
        return {}
    try:
        return yaml.safe_load(yaml_text) or {}
    except Exception:
        return {}


def valid_kode_by_level(kode_unik: str, level: str) -> bool:
    """
    Validasi format kode_unik berdasarkan level:
      - level 1: "4"
      - level 2: "4.41"
      - level 3: "4.41.413"
    """
    pat = {
        "1": r"^\d+$",
        "2": r"^\d+\.\d+$",
        "3": r"^\d+\.\d+\.\d+$",
    }.get(level, r"^.+$")
    return re.match(pat, kode_unik) is not None


def sha256_text(*parts: str) -> str:
    """Checksum gabungan beberapa string (untuk deteksi perubahan konten)."""
    h = hashlib.sha256()
    for p in parts:
        h.update((p or "").encode("utf-8"))
    return h.hexdigest()


def soft_segments(text: str, max_chars: int = 6000) -> List[str]:
    """
    Memecah teks panjang menjadi beberapa segmen "lembut" (berdasarkan paragraf)
    agar tidak memotong kalimat secara brutal. Setiap segmen ≤ max_chars.
    """
    t = (text or "").strip()
    if len(t) <= max_chars:
        return [t]
    paras = [p.strip() for p in t.split("\n\n") if p.strip()]
    segs, cur = [], ""
    for p in paras:
        if len(cur) + len(p) + 2 <= max_chars:
            cur = f"{cur}\n\n{p}" if cur else p
        else:
            if cur:
                segs.append(cur)
            cur = p
    if cur:
        segs.append(cur)
    return segs


# -----------------------------
# PEMBUNGKUS PEMANGGIL EMBED
# -----------------------------

class GeminiEmbedder:
    """
    Wrapper untuk Google Gemini Embeddings.
    - task_type: RETRIEVAL_DOCUMENT (khusus dokumen). Untuk kueri gunakan RETRIEVAL_QUERY.
    - output_dimensionality: jika di-set (768/1536/3072), vektor distandarkan (cosine-friendly).
    """
    def __init__(self, api_key: str, model: str, output_dimensionality: Optional[int] = None):
        self.client = genai.Client(api_key=api_key)
        self.model = model
        self.dim = output_dimensionality

    def embed_document(self, text: str, title: Optional[str] = None) -> List[float]:
        """
        Mengubah teks dokumen menjadi vektor embedding.
        - title (opsional) memberi sinyal tambahan (nama akun/jalur).
        """
        cfg = types.EmbedContentConfig(
            task_type="RETRIEVAL_DOCUMENT",
            title=(title[:200] if title else None),
            output_dimensionality=self.dim if self.dim else None
        )
        resp = self.client.models.embed_content(
            model=self.model,
            contents=text,
            config=cfg,
        )
        vec = np.array(resp.embeddings[0].values, dtype=np.float32)

        # Jika dimensi bukan default 3072, normalisasi agar jarak cosine konsisten
        if self.dim and self.dim != 3072:
            n = np.linalg.norm(vec)
            if n > 0:
                vec = vec / n
        return vec.tolist()


# ------------------------------------------
# PARSER .md -> (meta_flat, chunk_to_embed)
# ------------------------------------------

def parse_md_file(path: str) -> Tuple[Dict[str, Any], str, str]:
    """
    Membaca satu file .md dan menghasilkan:
      - meta_flat: metadata datar (flat) untuk disimpan di Chroma.
      - chunk_to_embed: teks "augmented" yang akan di-embed.
      - yaml_text: isi front-matter mentah (untuk checksum).
    """
    with open(path, "r", encoding="utf-8") as fh:
        raw = fh.read()

    yaml_text, rest = split_front_matter(raw)
    meta = load_yaml_safe(yaml_text)
    _, chunk_to_embed = split_augmented_block(rest)

    # Ambil data penting dari front-matter
    kategori = str(meta.get("kategori_utama", "") or "")
    level = str(meta.get("level", "") or "")
    hierarki = meta.get("hierarki", {}) or {}
    kode_unik = str(meta.get("kode_unik") or meta.get("nilai_di_basis_data") or "").strip()
    nilai_di_basis_data =str(meta.get("nilai_di_basis_data") or "")
    status_definisi = str(meta.get("status_definisi", "") or "")
    kualitas = meta.get("kualitas_data", {}) or {}
    versi = str(meta.get("versi_dokumen_terbaru") or kualitas.get("versi") or "").strip()

    # Alias/singkatan untuk router hint (filter/rerank cepat di runtime)
    alias = to_list(meta.get("alias"))
    variasi = to_list(meta.get("catatan_singkatan_ejaan"))

    # Bentuk jalur hierarki readable
    jalur = build_jalur(hierarki)

    # Jika kode_unik kosong, coba susun dari l1_kode.l2_kode.l3_kode
    if not kode_unik:
        parts = [x for x in (hierarki.get("l1_kode"), hierarki.get("l2_kode"), hierarki.get("l3_kode")) if x]
        kode_unik = ".".join(parts)

    # Metadata disimpan FLAT (primitive); nested diserialisasi ke JSON string
    meta_flat = {
        "file_path": path,
        "kategori": kategori,
        "level": level,
        "jalur": jalur,
        "kode_unik": kode_unik,
        "nilai_di_basis_data": nilai_di_basis_data,
        "status_definisi": status_definisi,
        "versi": versi,  # akan diisi default jika kosong (di main)
        "alias_join": "; ".join(alias + variasi),
        "router_hint": (("; ".join(alias + variasi) + " " + jalur).lower()).strip(),
        "hierarki_json": json.dumps(hierarki, ensure_ascii=False),
        "kualitas_json": json.dumps(kualitas, ensure_ascii=False)
    }
    return meta_flat, chunk_to_embed, (yaml_text or "")


# -----------------------------
# Chroma: buat koleksi & upsert
# -----------------------------

def ensure_collection(db_path: str, name: str):
    """
    Membuat/mengambil koleksi Chroma persistent dengan metrik cosine.
    """
    client_db = chromadb.PersistentClient(path=db_path)
    coll = client_db.get_or_create_collection(
        name=name,
        metadata={"hnsw:space": "cosine"}  # penting: jarak cosine
    )
    return coll


def upsert_one(coll, embedder: GeminiEmbedder, meta: Dict[str, Any], chunk_text: str) -> Tuple[str, bool]:
    """
    Upsert satu dokumen (akun atau segmen) ke Chroma.

    - ID: "APBD:{versi}:{kode_unik}" + optional "#seg" (untuk segmen ke-2/3/…).
    - Jika checksum sama → no-op (skip).
    - Jika sudah ada tapi checksum beda → delete & add (upsert sederhana).
    """
    kode_unik = (meta.get("kode_unik") or "").strip()
    versi = (meta.get("versi") or "").strip()
    seg = meta.get("segment")  # integer jika ada segmentasi
    if not kode_unik:
        raise ValueError("kode_unik tidak ditemukan.")
    doc_id = f"APBD:{versi}:{kode_unik}" + (f"#{seg}" if seg else "")

    # Cek eksistensi → skip jika konten identik (berdasarkan checksum)
    try:
        existing = coll.get(ids=[doc_id])
        if existing.get("ids"):
            old_meta = existing.get("metadatas", [{}])[0] or {}
            if old_meta.get("checksum") == meta.get("checksum"):
                # Tidak berubah → tidak perlu re-embed / re-add
                return doc_id, False
            # Berubah → hapus dulu (upsert sederhana)
            coll.delete(ids=[doc_id])
            created = False
        else:
            created = True
    except Exception:
        created = True

    # Buat judul ringkas untuk memberi sinyal semantik ke embedder
    title = f"Akun {kode_unik} – {meta.get('jalur','')}".strip(" –")
    vec = embedder.embed_document(chunk_text, title=title)

    # Simpan ke Chroma
    coll.add(
        ids=[doc_id],
        embeddings=[vec],
        documents=[chunk_text],
        metadatas=[meta],
    )
    return doc_id, created


# --------------
# ENTRY POINT
# --------------

def main():
    ap = argparse.ArgumentParser(description="Embed akun APBD ke ChromaDB (Gemini embeddings).")
    ap.add_argument("--src", default="./rag/account_definition", help="Folder sumber .md")
    ap.add_argument("--db", default="./rag/chroma_db", help="Path ChromaDB (persistent)")
    ap.add_argument("--collection", default="apbd_accounts", help="Nama koleksi Chroma")
    ap.add_argument("--model", default="gemini-embedding-001", help="Model embedding Gemini")
    ap.add_argument("--default-versi", default="", help="Override versi jika front-matter kosong")
    ap.add_argument("--dim", type=int, default=None, help="Output dimensionality (mis. 768/1536/3072)")
    ap.add_argument("--max-chars", type=int, default=8000, help="Batas panjang per segmen (karakter)")
    args = ap.parse_args()

    # method 1: using os
    cwd = os.getcwd()
    print(cwd)

    # Muat API key dari .env (GOOGLE_API_KEY lebih diutamakan)
    load_dotenv()
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        print("ERROR: GOOGLE_API_KEY / GEMINI_API_KEY tidak ditemukan di .env", file=sys.stderr)
        sys.exit(1)

    # Siapkan embedder & koleksi Chroma
    embedder = GeminiEmbedder(api_key=api_key, model=args.model, output_dimensionality=args.dim)
    collection = ensure_collection(args.db, args.collection)

    # Kumpulkan semua file .md (urut agar deterministik)
    md_files: List[str] = []
    print(args.src)
    for root, _, files in os.walk(args.src):
        for f in files:
            print(f)
            if f.lower().endswith(".md"):
                md_files.append(os.path.join(root, f))
    md_files.sort()

    if not md_files:
        print(f"Tidak ada .md di '{args.src}'", file=sys.stderr)
        sys.exit(1)

    new_count = upd_count = fail_count = skip_count = 0

    for path in tqdm(md_files, desc="Embedding", unit="file"):
        try:
            # Parse file → metadata flat + chunk augmented + YAML mentah
            meta, chunk, yaml_text = parse_md_file(path)

            # Isi default versi (CLI override > front-matter > fallback "2025")
            if args.default_versi:
                meta["versi"] = str(args.default_versi)
            if not meta.get("versi"):
                meta["versi"] = "2025"

            # VALIDASI WAJIB: kategori/level/kode_unik
            kat = (meta.get("kategori") or "").strip()
            lvl = str(meta.get("level") or "").strip()
            kode = (meta.get("kode_unik") or "").strip()
            if kat not in KAT_OK:
                skip_count += 1
                tqdm.write(f"[SKIP] kategori tidak valid: {kat} :: {path}")
                continue
            if lvl not in LVL_OK:
                skip_count += 1
                tqdm.write(f"[SKIP] level tidak valid: {lvl} :: {path}")
                continue
            if not valid_kode_by_level(kode, lvl):
                skip_count += 1
                tqdm.write(f"[SKIP] kode_unik '{kode}' tidak cocok level {lvl} :: {path}")
                continue

            # Guard konten kosong
            chunk = (chunk or "").strip()
            if not chunk:
                skip_count += 1
                tqdm.write(f"[SKIP] chunk kosong :: {path}")
                continue

            # Hitung checksum (untuk deteksi perubahan konten)
            meta["checksum"] = sha256_text(yaml_text, chunk)

            # Auto-segmen jika terlalu panjang (lebih aman terhadap limit token embedder)
            segments = soft_segments(chunk, max_chars=args.max_chars)
            total = len(segments)

            # Upsert tiap segmen (jika hanya 1 segmen, tanpa suffix)
            for idx, seg in enumerate(segments, start=1):
                meta_seg = dict(meta)
                if total > 1:
                    meta_seg["segment"] = idx
                    meta_seg["segments"] = total

                doc_id, created = upsert_one(collection, embedder, meta_seg, seg)
                tag = "[ADD]" if created else "[UPSERT]"
                suffix = f"#{idx}" if total > 1 else ""
                tqdm.write(f"{tag} {doc_id}{suffix}")

                if created:
                    new_count += 1
                else:
                    upd_count += 1

        except Exception as e:
            fail_count += 1
            tqdm.write(f"[FAIL] {path} :: {e}")

    # Ringkasan akhir proses
    print("\n=== RINGKASAN ===")
    print(f"Berkas dipindai   : {len(md_files)}")
    print(f"Dokumen baru      : {new_count}")
    print(f"Dokumen di-update : {upd_count}")
    print(f"Skip              : {skip_count}")
    print(f"Gagal             : {fail_count}")
    try:
        print(f"Total dalam koleksi '{args.collection}': {collection.count()}")
    except Exception:
        pass


if __name__ == "__main__":
    main()
