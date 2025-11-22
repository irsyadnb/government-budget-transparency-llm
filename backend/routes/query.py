from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
import duckdb
import sys
from pathlib import Path

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import DUCKDB_PATH

router = APIRouter()

class TrendReq(BaseModel):
    year_from: int
    year_to: int
    provinsi: str | None = None
    jenis: str | None = Field(default=None, pattern="^(Anggaran|Realisasi)$")
    region_level: str | None = Field(default=None, pattern="^(provinsi|kabkota)$")  # avoid double count if needed

@router.post("/trend")
def trend(req: TrendReq):
    if req.year_from > req.year_to:
        raise HTTPException(400, "year_from must be <= year_to")
    con = duckdb.connect(DUCKDB_PATH, read_only=True)
    sql = """
      SELECT year, SUM(value_idr) AS total
      FROM fact_apbd_v
      WHERE year BETWEEN ? AND ?
    """
    params: list = [req.year_from, req.year_to]

    if req.provinsi:
        sql += " AND replace(lower(trim(provinsi)), 'provinsi ', '') = replace(lower(trim(?)), 'provinsi ', '')"
        params.append(req.provinsi)

    if req.jenis:
        sql += " AND lower(trim(jenis)) = lower(trim(?))"
        params.append(req.jenis)

    if req.region_level:
        sql += " AND region_level = ?"
        params.append(req.region_level)

    sql += " GROUP BY year ORDER BY year"
    try:
        df = con.execute(sql, params).fetch_df()
    finally:
        con.close()
    return {"sql": sql, "params": params, "rows": df.to_dict(orient="records")}

class TopRegionsReq(BaseModel):
    year: int
    jenis: str = Field(pattern="^(Anggaran|Realisasi)$")
    topN: int = Field(default=10, ge=1, le=50)
    region_level: str | None = Field(default=None, pattern="^(provinsi|kabkota)$")

@router.post("/top_regions")
def top_regions(req: TopRegionsReq):
    con = duckdb.connect(DUCKETB_PATH if False else DUCKDB_PATH, read_only=True)  # keep DUCKDB_PATH; typo guard removed in your file
    sql = """
      SELECT provinsi, SUM(value_idr) AS total
      FROM fact_apbd_v
      WHERE year = ? AND lower(trim(jenis)) = lower(trim(?))
    """
    params: list = [req.year, req.jenis]

    if req.region_level:
        sql += " AND region_level = ?"
        params.append(req.region_level)

    sql += " GROUP BY provinsi ORDER BY total DESC LIMIT ?"
    params.append(req.topN)

    try:
        df = con.execute(sql, params).fetch_df()
    finally:
        con.close()
    return {"sql": sql, "params": params, "rows": df.to_dict(orient="records")}
