# rag/builder.py
from pathlib import Path
import json, re, pickle
from rank_bm25 import BM25Okapi

RAG_DIR = Path("rag")
KNOW_DIR = Path("knowledge")
DOCSTORE = RAG_DIR / "docstore.jsonl"
INDEX = RAG_DIR / "bm25.pkl"

FILES_ORDER = [
    "schema.md",
    "viz_policy.md",
    "dq_policy.md",
    "regions.md",
    "accounts.md",
    # add more later if needed
]

def tokenize(text: str) -> list[str]:
    return [t for t in re.split(r"[^0-9a-zA-Z]+", text.lower()) if t]

def chunk(text: str) -> list[str]:
    # Simple, deterministic: split by blank lines, keep non-empty paragraphs.
    parts = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    # If a paragraph is very long, split by sentences ~700–900 chars chunks
    out = []
    for p in parts:
        if len(p) <= 900:
            out.append(p)
        else:
            # naive sentence-ish split
            acc = []
            for sent in re.split(r"(?<=[\.\:\;])\s+", p):
                acc.append(sent)
                if sum(len(s) for s in acc) > 800:
                    out.append(" ".join(acc)); acc = []
            if acc:
                out.append(" ".join(acc))
    return out

def build():
    RAG_DIR.mkdir(exist_ok=True)
    docs = []
    for fname in FILES_ORDER:
        p = KNOW_DIR / fname
        if not p.exists():
            continue
        text = p.read_text(encoding="utf-8")
        for idx, ch in enumerate(chunk(text)):
            docs.append({
                "id": f"{fname}#{idx}",
                "source": fname,
                "text": ch,
            })

    # write docstore.jsonl
    with DOCSTORE.open("w", encoding="utf-8") as f:
        for d in docs:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")

    # tokens and BM25
    tokens_list = [tokenize(d["text"]) for d in docs]
    bm25 = BM25Okapi(tokens_list)  # constructed to validate corpus; we store tokens for portability

    with INDEX.open("wb") as f:
        pickle.dump({"doc_ids": [d["id"] for d in docs], "tokens": tokens_list}, f)

    print({"ok": True, "docs": len(docs), "docstore": str(DOCSTORE), "index": str(INDEX)})

if __name__ == "__main__":
    build()
