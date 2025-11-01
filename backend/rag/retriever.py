# rag/retriever.py
from pathlib import Path
import json, re, pickle
from rank_bm25 import BM25Okapi

def _tokenize(text: str) -> list[str]:
    return [t for t in re.split(r"[^0-9a-zA-Z]+", text.lower()) if t]

# NEW — minimal Indonesian→English synonyms
INDO_SYNONYMS = {
    "tren": ["trend", "line", "timeseries", "time", "series"],
    "realisasi": ["actuals", "actual"],
    "anggaran": ["budget", "plan"],
    "komposisi": ["composition", "proportion", "share", "stacked"],
    "porsi": ["proportion", "percent", "share", "stacked"],
    "belanja": ["spending", "expenditure"],
    "modal": ["capital", "capex"],
    "perbandingan": ["comparison", "compare", "grouped"],
    "provinsi": ["province"],
    "kabkota": ["district", "city", "municipality"],
    "panas": ["heatmap"],   # as in "peta panas"
    "peta": ["map", "heatmap"],
    "kategori": ["category", "categories"],
}

# Phrase-level expansions (order matters)
PHRASE_SYNONYMS = {
    "belanja modal": ["capital expenditure", "capital", "capex"],
    "anggaran vs realisasi": ["budget vs actuals", "grouped bar", "comparison"],
}

class Retriever:
    def __init__(self, rag_dir: Path):
        self.base = Path(rag_dir)
        self.docstore_path = self.base / "docstore.jsonl"
        self.index_path = self.base / "bm25.pkl"

        if not self.docstore_path.exists() or not self.index_path.exists():
            raise RuntimeError("Missing docstore/index. Run: python .\\rag\\builder.py")

        self.docs: list[dict] = []
        with self.docstore_path.open("r", encoding="utf-8") as f:
            for line in f:
                self.docs.append(json.loads(line))

        with self.index_path.open("rb") as f:
            obj = pickle.load(f)
        self.doc_ids: list[str] = obj["doc_ids"]
        self.tokens_list: list[list[str]] = obj["tokens"]
        self.bm25 = BM25Okapi(self.tokens_list)

        # Slight prior to keep schema/viz policy near the top
        self.source_bonus = {"schema.md": 1.25, "viz_policy.md": 1.35, "dq_policy.md": 1.10}

    def _expand_query_tokens(self, query: str) -> list[str]:
        tokens = _tokenize(query)
        q_lower = query.lower()

        # phrase expansions
        for phrase, syns in PHRASE_SYNONYMS.items():
            if phrase in q_lower:
                for s in syns:
                    tokens.extend(_tokenize(s))

        # token expansions
        base = list(tokens)
        for t in base:
            for s in INDO_SYNONYMS.get(t, []):
                tokens.extend(_tokenize(s))

        return tokens

    def retrieve(self, query: str, k: int = 5) -> list[dict]:
        q_tokens = self._expand_query_tokens(query)
        scores = self.bm25.get_scores(q_tokens)

        ranked = []
        for i, score in enumerate(scores):
            src = self.docs[i]["source"]
            ranked.append((score * self.source_bonus.get(src, 1.0), i))

        ranked.sort(reverse=True)
        out = []
        for _, i in ranked[:k]:
            d = self.docs[i].copy()
            d["score"] = float(scores[i])  # raw score for transparency
            out.append(d)
        return out
