"""Read-only SQL execution. Every query the model writes goes through here.

Three independent layers, so one mistake does not open the database:
1. A text check: one statement, must start with SELECT or WITH, no write keywords.
2. The connection is opened read-only (SQLite URI mode=ro) with query_only on.
3. An authorizer callback allows only reads of the known tables and a
   short list of SQL functions; everything else is denied by SQLite itself.
Plus a row cap (rows beyond it are never fetched) and an instruction-count
budget that aborts runaway queries.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from .data import REFERENCE_DATE

ALLOWED_TABLES = {"brands", "products", "creatives", "daily_stats"}
MAX_ROWS = 50
# SQLite VM instructions between progress-handler calls, and how many calls we allow.
_PROGRESS_STEP = 10_000
_MAX_PROGRESS_CALLS = 2_000  # ~20M VM instructions; a full-table aggregate needs well under 1M

_FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|ATTACH|DETACH|PRAGMA|VACUUM|REINDEX|"
    r"ANALYZE|BEGIN|COMMIT|ROLLBACK|SAVEPOINT|RELEASE)\b",
    re.IGNORECASE,
)
# Clock-reading SQL. Answers must depend on the data's fixed "today", not the machine's clock.
_CLOCK = re.compile(r"'now'|\bCURRENT_(?:DATE|TIME|TIMESTAMP)\b", re.IGNORECASE)
# Equality between two *_id columns. In this schema every valid join uses the same key
# name on both sides (creatives.product_id = products.product_id), so differing names
# (daily_stats.creative_id = products.product_id) are always a wrong join.
_ID_EQ = re.compile(r"(?:\b\w+\.)?\b(\w+_id)\s*=\s*(?:\b\w+\.)?\b(\w+_id)\b", re.IGNORECASE)
JOIN_PATH = ("daily_stats.creative_id = creatives.creative_id, creatives.product_id = products.product_id, "
             "products.brand_id = brands.brand_id")
_ALLOWED_FUNCTIONS = {
    "sum", "count", "avg", "min", "max", "total", "round", "abs", "coalesce", "ifnull",
    "nullif", "cast", "date", "datetime", "strftime", "julianday", "lower", "upper",
    "length", "substr", "trim", "replace", "instr", "printf", "group_concat", "iif",
    "row_number", "rank", "dense_rank", "lag", "lead", "first_value", "last_value",
}


class QueryRejected(Exception):
    """Raised for a query that fails validation or is denied at execution."""


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[tuple]
    truncated: bool = False
    warnings: list[str] = field(default_factory=list)


def validate(sql: str, allow_clock: bool = False, check_joins: bool = True) -> str:
    """Return a normalized single SELECT statement or raise QueryRejected."""
    if not isinstance(sql, str) or not sql.strip():
        raise QueryRejected("empty query")
    q = sql.strip()
    # Models often wrap SQL in markdown fences.
    q = re.sub(r"^```(?:sql)?\s*|\s*```$", "", q, flags=re.IGNORECASE).strip()
    q = q.rstrip(";").strip()
    if "--" in q or "/*" in q:
        raise QueryRejected("SQL comments are not allowed; send the bare query")
    if ";" in q:
        raise QueryRejected("only one statement is allowed")
    first = q.split(None, 1)[0].upper() if q.split() else ""
    if first not in {"SELECT", "WITH"}:
        raise QueryRejected(f"only SELECT/WITH queries are allowed, got {first or 'nothing'}")
    m = _FORBIDDEN.search(q)
    if m:
        raise QueryRejected(f"keyword {m.group(1).upper()} is not allowed (read-only)")
    if not allow_clock and _CLOCK.search(q):
        raise QueryRejected(
            f"'now'/CURRENT_DATE read the machine clock; use explicit dates (today is {REFERENCE_DATE.isoformat()})")
    if check_joins:
        for a, b in _ID_EQ.findall(q):
            if a.lower() != b.lower():
                raise QueryRejected(f"join key mismatch: {a} = {b}. Valid joins: {JOIN_PATH}")
    return q


def _authorizer(action, arg1, arg2, dbname, source):
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ:
        # arg1 = table name. CTE / subquery reads report no real table name.
        if arg1 in ALLOWED_TABLES or arg1 is None:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_FUNCTION:
        return sqlite3.SQLITE_OK if (arg2 or "").lower() in _ALLOWED_FUNCTIONS else sqlite3.SQLITE_DENY
    if action == getattr(sqlite3, "SQLITE_RECURSIVE", -1):
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def connect_readonly(db_path: str | Path) -> sqlite3.Connection:
    p = Path(db_path).resolve()
    if not p.exists():
        raise FileNotFoundError(f"database not found: {p} (run: python -m nl2sql.data {p})")
    con = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True, timeout=5)
    con.execute("PRAGMA query_only = ON")
    con.set_authorizer(_authorizer)
    return con


def run_readonly(db_path: str | Path, sql: str, max_rows: int = MAX_ROWS,
                 allow_clock: bool = False, check_joins: bool = True) -> QueryResult:
    q = validate(sql, allow_clock=allow_clock, check_joins=check_joins)
    con = connect_readonly(db_path)
    calls = 0

    def _budget():
        nonlocal calls
        calls += 1
        return 1 if calls > _MAX_PROGRESS_CALLS else 0  # non-zero aborts the query

    con.set_progress_handler(_budget, _PROGRESS_STEP)
    try:
        cur = con.execute(q)
        rows = cur.fetchmany(max_rows + 1)
        cols = [d[0] for d in (cur.description or [])]
    except sqlite3.DatabaseError as e:
        msg = str(e)
        if "interrupted" in msg:
            raise QueryRejected("query exceeded the execution budget; simplify it") from None
        if "not authorized" in msg or "prohibited" in msg:
            raise QueryRejected(f"denied by read-only policy: {msg}") from None
        raise  # ordinary SQL errors go back to the model so it can fix them
    finally:
        con.close()
    truncated = len(rows) > max_rows
    return QueryResult(columns=cols, rows=rows[:max_rows], truncated=truncated)
