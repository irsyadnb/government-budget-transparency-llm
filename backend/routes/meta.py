from fastapi import APIRouter
import duckdb, os
from ..config import DUCKDB_PATH

router = APIRouter()

@router.get("/schema")
def schema():
    if not os.path.exists(DUCKDB_PATH):
        return {"error": f"DB not found at {DUCKDB_PATH}"}
    con = duckdb.connect(DUCKDB_PATH, read_only=True)
    cols = con.execute("DESCRIBE fact_apbd_v").fetchall()
    con.close()
    return {
        "view": "fact_apbd_v",
        "columns": [{"name": c[0], "type": c[1]} for c in cols],
    }
