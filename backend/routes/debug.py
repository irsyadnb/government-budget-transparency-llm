# backend/routes/debug.py
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
import duckdb
from ..config import DUCKDB_PATH
from ..deps import retriever
from sqlguard.whitelist import from_duckdb
from sqlguard.validator import validate_sql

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

@router.get("/search")
def search(q: str = Query(...), k: int = Query(5, ge=1, le=20)):
    if retriever is None:
        raise HTTPException(503, "Retriever not initialized. Run: python .\\rag\\builder.py")
    results = retriever.retrieve(q, k=k)
    # return compact preview
    for r in results:
        t = r["text"].replace("\n", " ")
        r["preview"] = t[:220] + ("..." if len(t) > 220 else "")
    return {"query": q, "k": k, "results": results}

@router.post("/sqlguard")
def sqlguard(req: SqlReq):
    try:
        wl = from_duckdb(DUCKDB_PATH, table="fact_apbd_v")
        ok, errors, normalized = validate_sql(req.sql, wl)
        if not ok:
            raise HTTPException(status_code=400, detail={"errors": errors})
        return {"ok": True, "normalized_sql": normalized}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))