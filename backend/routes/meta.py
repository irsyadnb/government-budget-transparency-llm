from fastapi import APIRouter
import duckdb, os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import DUCKDB_PATH

router = APIRouter()

@router.get("/schema")
def schema():
    if not os.path.exists(DUCKDB_PATH):
        return {"error": f"DB not found at {DUCKDB_PATH}"}
    con = duckdb.connect(DUCKDB_PATH, read_only=True)
    try:
        rows = con.execute("DESCRIBE fact_apbd_v").fetchall()
    finally:
        con.close()
    return {
        "view": "fact_apbd_v",
        "columns": [{"name": r[0], "type": r[1]} for r in rows],
    }
