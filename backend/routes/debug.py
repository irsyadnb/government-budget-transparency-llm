# backend/routes/debug.py
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
import duckdb
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import DUCKDB_PATH

router = APIRouter()

class SqlReq(BaseModel):
    sql: str

@router.get("/coverage")
def coverage(provinsi: str = Query(...), jenis: str = Query(...)):
    sql = """
      SELECT year, region_level, COUNT(*) AS n
      FROM fact_apbd_v
      WHERE lower(regexp_replace(trim(provinsi), '^provinsi\\s+', '')) =
            lower(regexp_replace(trim(?), '^provinsi\\s+', ''))
        AND lower(trim(jenis)) = lower(trim(?))
      GROUP BY year, region_level
      ORDER BY year, region_level
    """
    con = duckdb.connect(DUCKDB_PATH, read_only=True)
    rows = con.execute(sql, [provinsi, jenis]).fetchall()
    con.close()
    return {"provinsi": provinsi, "jenis": jenis,
            "rows": [{"year": y, "region_level": rl, "n": n} for y, rl, n in rows]}