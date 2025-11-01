from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
import duckdb
from ..config import DUCKDB_PATH

router = APIRouter()

class TrendReq(BaseModel):
    year_from: int
    year_to: int
    provinsi: str | None = None
    jenis: str | None = Field(default=None, pattern="^(Anggaran|Realisasi)$")

@router.post("/trend")
def trend(req: TrendReq):
    con = duckdb.connect(DUCKDB_PATH, read_only=True)
    params = {"yf": req.year_from, "yt": req.year_to}
    sql = """
      SELECT year, SUM(value_idr) AS total
      FROM fact_apbd_v
      WHERE year BETWEEN $yf AND $yt
    """
    if req.provinsi:
        sql += " AND provinsi = $prov"
        params["prov"] = req.provinsi
    if req.jenis:
        sql += " AND jenis = $jenis"
        params["jenis"] = req.jenis
    sql += " GROUP BY year ORDER BY year"
    try:
        df = con.execute(sql, params).fetch_df()
    finally:
        con.close()
    return {"sql": sql, "params": params, "rows": df.to_dict(orient="records")}
