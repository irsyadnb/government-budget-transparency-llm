from fastapi import APIRouter
from ..config import DUCKDB_PATH
import os

router = APIRouter()

@router.get("/")
def health():
    exists = os.path.exists(DUCKDB_PATH)
    size = os.path.getsize(DUCKDB_PATH) if exists else 0
    return {"status":"ok","duckdb_path": DUCKDB_PATH, "db_exists": exists, "db_size": size}
