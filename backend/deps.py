# backend/deps.py
from pathlib import Path
from .db.duck import DuckStore
from .config import DUCKDB_PATH
from .rag.retriever import Retriever

duck = DuckStore(DUCKDB_PATH)

# Retriever is optional at boot; raise a clear error if index missing
try:
    retriever = Retriever(Path("rag"))
except Exception as e:
    retriever = None
    # You can log this if you want; endpoints will guard against None.
