from __future__ import annotations
from dataclasses import dataclass, field
from typing import Set
import duckdb

DEFAULT_AGGS: Set[str] = {"SUM", "AVG", "MIN", "MAX", "COUNT"}

@dataclass(frozen=True)
class Whitelist:
    table: str
    allowed_columns: Set[str]
    allowed_aggs: Set[str] = field(default_factory=lambda: set(DEFAULT_AGGS))
    max_limit: int = 5000
    default_limit: int = 1000

def from_duckdb(db_path: str, table: str = "fact_apbd_v") -> Whitelist:
    con = duckdb.connect(db_path, read_only=True)
    try:
        rows = con.execute(f"DESCRIBE {table}").fetchall()
    finally:
        con.close()
    cols = {r[0] for r in rows}
    return Whitelist(table=table, allowed_columns=cols)
