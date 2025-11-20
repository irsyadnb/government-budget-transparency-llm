from pathlib import Path
import duckdb

import re
from typing import List
import sqlglot
from sqlglot import exp

# 1. Statements that we consider unsafe (non read-only)
UNSAFE_STATEMENT_TYPES = {
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Create,
    exp.Alter,
    exp.Drop,
    exp.Merge,
    exp.Grant,
    exp.Revoke,
    exp.Transaction,
    exp.Use,
    exp.Set,        # e.g. SET some var / pragma
    exp.Analyze,
}


class UnsafeQueryError(Exception):
    pass


def _has_forbidden_tokens(raw_sql: str) -> List[str]:
    """
    Very cheap pre-screening of obvious bad patterns.
    You can tune this list.
    """
    forbidden = []

    # Disallow inline comments that can hide injected content
    if "--" in raw_sql or "/*" in raw_sql or "*/" in raw_sql:
        forbidden.append("comments")

    # Disallow explicit statement terminators to prevent stacked statements
    if ";" in raw_sql.strip().rstrip(";"):
        # A trailing ";" alone is OK; interior semicolons are not.
        forbidden.append("multiple statements via ';'")

    # Disallow exec/call (procedure-style execution)
    lowered = raw_sql.lower()
    if re.search(r"\bexec\b", lowered):
        forbidden.append("EXEC")
    if re.search(r"\bcall\b", lowered):
        forbidden.append("CALL")

    return forbidden


def validate_read_only_select(raw_sql: str) -> str:
    """
    Validate that 'raw_sql' is a *single*, read-only SELECT statement.

    Raises UnsafeQueryError if:
      - multiple statements are present,
      - or any non-SELECT statement is present,
      - or obviously dangerous tokens are found.

    Returns the normalized SQL string if safe.
    """

    # 0. Cheap lexical checks for obvious red flags.
    tokens = _has_forbidden_tokens(raw_sql)
    if tokens:
        raise UnsafeQueryError(f"Forbidden constructs detected: {', '.join(tokens)}")

    # 1. Parse with sqlglot (dialect duckdb is close to standard; adjust if needed)
    try:
        # parse returns a list of Expression trees (one per statement)
        parsed = sqlglot.parse(raw_sql, read="duckdb")
    except sqlglot.errors.ParseError as e:
        raise UnsafeQueryError(f"SQL parse error: {e}") from e

    # 2. Only allow exactly one top-level statement
    if len(parsed) != 1:
        raise UnsafeQueryError("Exactly one SQL statement is required.")

    root = parsed[0]

    # 3. Top-level must be SELECT or WITH containing SELECT
    #    In sqlglot, a CTE block is typically exp.With, whose .this is the main query.
    main = root
    if isinstance(root, exp.With):
        main = root.this

    if not isinstance(main, exp.Select):
        raise UnsafeQueryError("Only read-only SELECT queries are allowed.")

    # 4. Walk the tree and ensure there are no unsafe expressions
    for node in root.walk():
        if isinstance(node, tuple(UNSAFE_STATEMENT_TYPES)):
            raise UnsafeQueryError(f"Non read-only statement detected: {type(node).__name__}")

    # If you want to disallow DDL/DML via function calls, you can
    # inspect exp.Func nodes here (e.g., system calls, PRAGMA, etc.)
    # Example: block PRAGMA
    for func in root.find_all(exp.Func):
        name = func.name.lower() if func.name else ""
        if name in {"pragma"}:
            raise UnsafeQueryError(f"Forbidden function: {name}")

    # 5. Optionally, normalize/pretty-print the query to what you'll actually run
    normalized_sql = root.sql(dialect="duckdb")

    return normalized_sql

def execute(con,queries):

    result = ["" for i in range(len(queries))]

    for i in range(len(queries)):
        safe_query = validate_read_only_select(queries[i])

        try:
            rows = con.execute(safe_query).fetchall()
            print(safe_query)
            cols = [d[0] for d in con.description]
            print("Kolom:", ", ".join(cols))
            for r in rows:
                print(r)
            result[i] = rows
        except duckdb.CatalogException:
            print(f"(tabel {table_name} tidak ditemukan)")
        print("")

    return result