import duckdb, concurrent.futures, os

class DuckStore:
    def __init__(self, db_path: str):
        self.db_path = db_path
        # DuckDB is in-process. We open read-only for API stability.
        self._conn = duckdb.connect(db_path, read_only=False if not os.path.exists(db_path) else True)
        self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=4)

    def query(self, sql: str) -> list[dict]:
        def _run():
            cur = self._conn.execute(sql)
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]
        return self._pool.submit(_run).result()
