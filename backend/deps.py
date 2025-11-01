from .db.duck import DuckStore
from .config import DUCKDB_PATH

duck = DuckStore(DUCKDB_PATH)
