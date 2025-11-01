# sqlguard/validator.py
from __future__ import annotations
from typing import List, Tuple, Set
import sqlglot
from sqlglot import exp
from .whitelist import Whitelist

class ValidationError(Exception):
    pass

def _tables(node: exp.Expression) -> Set[str]:
    return {t.name for t in node.find_all(exp.Table)}

def _has(node: exp.Expression, kind) -> bool:
    return any(True for _ in node.find_all(kind))

def _all_columns(node: exp.Expression) -> Set[str]:
    """Unqualified column names referenced anywhere (select, where, group/order/having)."""
    cols: Set[str] = set()
    for c in node.find_all(exp.Column):
        # c.name is unqualified, e.g. "year" even if alias t.year
        if c.name != "*":
            cols.add(c.name)
    return cols

def _select_cols_and_aggs(sel: exp.Select) -> Tuple[Set[str], Set[str]]:
    """Columns directly selected and aggregate function names used."""
    nonagg_cols: Set[str] = set()
    aggs: Set[str] = set()
    for e in sel.expressions:
        # collect aggregate functions inside this select expression
        for a in e.find_all(exp.AggFunc):
            aggs.add(a.key.upper())  # SUM/AVG/...
        # detect columns not under an aggregate
        # heuristic: if expression contains any AggFunc ancestor, skip its columns
        for col in e.find_all(exp.Column):
            # climb parents to see if inside AggFunc
            p = col.parent
            inside_agg = False
            while p is not None:
                if isinstance(p, exp.AggFunc):
                    inside_agg = True
                    break
                p = p.parent
            if not inside_agg and col.name != "*":
                nonagg_cols.add(col.name)
    return nonagg_cols, aggs

def _group_by_cols(sel: exp.Select) -> Set[str]:
    g = sel.args.get("group")
    cols: Set[str] = set()
    if not g:
        return cols
    for e in g.expressions:
        if isinstance(e, exp.Column) and e.name != "*":
            cols.add(e.name)
        elif isinstance(e, exp.Literal):
            # group by 1,2 ... treat as ok and skip (cannot map reliably)
            continue
        else:
            # complex group-by expressions are not allowed in this phase
            cols.add(e.sql(dialect="duckdb"))
    return cols

def _limit_value(sel: exp.Select) -> int | None:
    lim = sel.args.get("limit")
    if not lim:
        return None
    try:
        return int(lim.expression.this)  # LIMIT <number>
    except Exception:
        return None


def validate_sql(sql_text: str, wl: Whitelist) -> Tuple[bool, List[str], str]:
    """
    Returns (ok, errors, normalized_sql).
    normalized_sql may append a default LIMIT if missing.
    """
    errors: List[str] = []
    try:
        node = sqlglot.parse_one(sql_text, read="duckdb")  # forgiving parser
    except Exception as e:
        return False, [f"Parse error: {e}"], ""

    # 1) Only SELECT, no UNION/EXCEPT/INTERSECT
    if not isinstance(node, exp.Select):
        return False, ["Only SELECT queries are allowed."], ""

    # 2) Block CTEs, subqueries, joins, window functions
    if _has(node, exp.With):
        errors.append("CTEs (WITH ...) are not allowed.")
    if _has(node, exp.Subquery) or _has(node, exp.Exists):
        errors.append("Subqueries are not allowed.")
    if _has(node, exp.Join):
        errors.append("JOINs are not allowed.")
    if _has(node, exp.Window):
        errors.append("Window functions are not allowed.")
    if errors:
        return False, errors, ""

    # 3) Exactly one table: fact_apbd_v
    tabs = _tables(node)
    if len(tabs) != 1:
        return False, [f"Exactly one table required; found {sorted(tabs)}"], ""
    if wl.table not in tabs:
        return False, [f"Only table '{wl.table}' is allowed."], ""

    # 4) Only allowed columns anywhere
    used_cols = _all_columns(node)
    not_allowed = used_cols - wl.allowed_columns
    if not_allowed:
        return False, [f"Columns not allowed: {sorted(not_allowed)}"], ""

    # 5) Aggregates must be from whitelist; non-aggregated SELECT cols must appear in GROUP BY
    nonagg_cols, aggs = _select_cols_and_aggs(node)
    bad_aggs = {a for a in aggs if a not in wl.allowed_aggs}
    if bad_aggs:
        return False, [f"Aggregate functions not allowed: {sorted(bad_aggs)}"], ""
    gcols = _group_by_cols(node)
    if nonagg_cols and not gcols:
        return False, ["GROUP BY required for non-aggregated columns in SELECT."], ""
    missing = nonagg_cols - gcols
    if missing:
        return False, [f"Columns not in GROUP BY: {sorted(missing)}"], ""

    # 6) LIMIT cap; inject default if absent
    limit = _limit_value(node)
    if limit is None:
        # FIX: use the correct arg name for Limit()
        node.set("limit", exp.Limit(expression=exp.Literal.number(wl.default_limit)))
        normalized = node.sql(dialect="duckdb")
        return True, [], normalized

    if limit > wl.max_limit:
        return False, [f"LIMIT exceeds cap ({limit} > {wl.max_limit})."], ""

    normalized = node.sql(dialect="duckdb")
    return True, [], normalized
