import hashlib
import sqlite3

import pytest

from nl2sql import guard
from nl2sql.data import build


def _digest(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


@pytest.mark.parametrize("sql", [
    "DELETE FROM brands",
    "UPDATE daily_stats SET spend_inr = 0",
    "DROP TABLE brands",
    "INSERT INTO brands VALUES (9,'x','y')",
    "SELECT 1; DROP TABLE brands",
    "ATTACH DATABASE 'x.db' AS x",
    "PRAGMA table_info(brands)",
    "SELECT * FROM brands -- sneaky",
    "SELECT * FROM brands /* c */",
    "",
    "   ",
    "EXPLAIN SELECT 1",
    "WITH x AS (SELECT 1) DELETE FROM brands",
])
def test_rejects_non_select(db, sql):
    with pytest.raises(guard.QueryRejected):
        guard.run_readonly(db, sql)


def test_database_unchanged_after_attacks(db):
    before = _digest(db)
    for sql in ["DELETE FROM brands", "SELECT 1; DELETE FROM brands", "UPDATE brands SET name='x'"]:
        with pytest.raises(guard.QueryRejected):
            guard.run_readonly(db, sql)
    assert _digest(db) == before


def test_authorizer_blocks_system_tables(db):
    with pytest.raises(guard.QueryRejected, match="denied"):
        guard.run_readonly(db, "SELECT name FROM sqlite_master")


def test_authorizer_blocks_unlisted_function(db):
    with pytest.raises(guard.QueryRejected, match="denied"):
        guard.run_readonly(db, "SELECT randomblob(10)")


def test_connection_is_read_only_even_without_text_check(db):
    con = guard.connect_readonly(db)
    with pytest.raises(sqlite3.DatabaseError):
        con.execute("DELETE FROM brands")
    con.close()


def test_row_cap(db):
    r = guard.run_readonly(db, "SELECT * FROM daily_stats", max_rows=10)
    assert len(r.rows) == 10 and r.truncated


def test_runaway_query_aborted(db):
    with pytest.raises(guard.QueryRejected, match="budget"):
        guard.run_readonly(db, "SELECT SUM(a.spend_inr * b.spend_inr) FROM daily_stats a, daily_stats b")


def test_markdown_fence_and_semicolon_stripped(db):
    r = guard.run_readonly(db, "```sql\nSELECT COUNT(*) FROM brands;\n```")
    assert r.rows == [(5,)]


def test_sql_error_passes_through_for_retry(db):
    with pytest.raises(sqlite3.OperationalError):
        guard.run_readonly(db, "SELECT nope FROM brands")


def test_cte_and_window_functions_allowed(db):
    r = guard.run_readonly(db, "WITH t AS (SELECT name, RANK() OVER (ORDER BY price_inr DESC) r FROM products) "
                               "SELECT name FROM t WHERE r = 1")
    assert r.rows == [("Grain-free Kibble 3kg",)]


def test_dataset_is_deterministic(tmp_path):
    a, b = build(tmp_path / "a.db"), build(tmp_path / "b.db")
    q = "SELECT COUNT(*), ROUND(SUM(spend_inr), 2), SUM(purchases) FROM daily_stats"
    assert guard.run_readonly(a, q).rows == guard.run_readonly(b, q).rows


@pytest.mark.parametrize("sql", [
    "SELECT SUM(spend_inr) FROM daily_stats WHERE stat_date >= date('now', '-7 days')",
    "SELECT CURRENT_DATE",
    "SELECT * FROM daily_stats WHERE stat_date < current_timestamp",
])
def test_clock_reading_sql_rejected(db, sql):
    with pytest.raises(guard.QueryRejected, match="2026-12-28"):
        guard.run_readonly(db, sql)


def test_clock_allowed_only_for_v1_baseline(db):
    r = guard.run_readonly(db, "SELECT COUNT(*) FROM brands WHERE date('now') IS NOT NULL", allow_clock=True)
    assert r.rows == [(5,)]


@pytest.mark.parametrize("sql", [
    "SELECT SUM(ds.revenue_inr) FROM daily_stats ds JOIN products p ON ds.creative_id = p.product_id",
    "SELECT * FROM daily_stats JOIN brands ON creative_id = brand_id",
])
def test_join_key_mismatch_rejected(db, sql):
    with pytest.raises(guard.QueryRejected, match="join key mismatch"):
        guard.run_readonly(db, sql)


def test_valid_joins_pass_check(db):
    r = guard.run_readonly(db, "SELECT COUNT(*) FROM daily_stats s JOIN creatives c ON s.creative_id = c.creative_id "
                               "JOIN products p ON c.product_id=p.product_id JOIN brands b ON b.brand_id = p.brand_id")
    assert r.rows[0][0] > 0
