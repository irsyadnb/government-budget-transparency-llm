# backend/routes/health.py
from fastapi import APIRouter
import sys
from pathlib import Path
import os

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import DUCKDB_PATH, CHROMA_DB_PATH

router = APIRouter()

@router.get("/health")
def health_check():
    """Health check endpoint untuk monitoring service."""
    duckdb_exists = os.path.exists(DUCKDB_PATH)
    chromadb_exists = os.path.exists(CHROMA_DB_PATH)
    
    status = "healthy" if (duckdb_exists and chromadb_exists) else "degraded"
    
    return {
        "status": status,
        "service": "APBD Explorer API",
        "version": "1.0.0",
        "databases": {
            "duckdb": {
                "path": DUCKDB_PATH,
                "exists": duckdb_exists,
            },
            "chromadb": {
                "path": CHROMA_DB_PATH,
                "exists": chromadb_exists,
            }
        }
    }
