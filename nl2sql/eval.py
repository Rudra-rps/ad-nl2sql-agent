"""Run the 30-question set through the agent and score it.

A question counts as correct when the agent's final SQL returns the same rows
as the gold SQL: same number of rows, and every value in each gold row appears
in a distinct predicted row (extra columns such as a metric next to a name are
fine; row order is ignored). Numbers match within 1% relative tolerance, and a
fraction also matches the same value expressed as a percentage.

Usage: python -m nl2sql.eval [--variant v1|v2|v3] [--limit N] [--out results/run.json]
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from . import agent, guard
from .data import build
from .questions import QUESTIONS

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "ads.db"


def _num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.replace(",", ""))
        except ValueError:
            return None
    return None


def values_equal(gold, pred) -> bool:
    g, p = _num(gold), _num(pred)
    if g is not None and p is not None:
        for cand in (p, p / 100.0, p * 100.0):
            if abs(cand - g) <= max(1e-9, 0.01 * abs(g)):
                return True
        return False
    return str(gold).strip().lower() == str(pred).strip().lower()


def row_covers(gold_row, pred_row) -> bool:
    used = set()
    for gv in gold_row:
        for i, pv in enumerate(pred_row):
            if i not in used and values_equal(gv, pv):
                used.add(i)
                break
        else:
            return False
    return True


def results_match(gold_rows, pred_rows) -> bool:
    if len(gold_rows) != len(pred_rows):
        return False

    def assign(i, free):
        if i == len(gold_rows):
            return True
        return any(row_covers(gold_rows[i], pred_rows[j]) and assign(i + 1, free - {j}) for j in free)

    return assign(0, frozenset(range(len(pred_rows))))


def evaluate(db, client=None, variant="v3", limit=None, verbose=True):
    records = []
    qs = QUESTIONS[:limit] if limit else QUESTIONS
    for i, (q, gold_sql) in enumerate(qs, 1):
        gold = guard.run_readonly(db, gold_sql).rows
        t0 = time.time()
        r = agent.run(q, db, client=client, variant=variant)
        pred = r.result.rows if r.result else None
        correct = pred is not None and results_match(gold, pred)
        rec = {
            "id": i, "question": q, "correct": correct, "final_sql": r.final_sql,
            "pred_rows": pred[:5] if pred else None, "gold_rows": gold[:5],
            "steps": len(r.steps), "sql_errors": r.sql_errors, "error": r.error,
            "seconds": round(time.time() - t0, 1),
        }
        records.append(rec)
        if verbose:
            mark = "PASS" if correct else "FAIL"
            print(f"[{i:2d}] {mark} {rec['seconds']:5.1f}s steps={rec['steps']} sqlerr={r.sql_errors}  {q}", flush=True)
            if not correct:
                print(f"      sql : {r.final_sql or r.error}\n      got : {rec['pred_rows']}\n      want: {gold[:5]}", flush=True)
    n = len(records)
    summary = {
        "variant": variant,
        "questions": n,
        "correct": sum(r["correct"] for r in records),
        "accuracy": round(sum(r["correct"] for r in records) / n, 3) if n else 0,
        "no_final_answer": sum(1 for r in records if r["error"]),
        "avg_steps": round(sum(r["steps"] for r in records) / n, 2) if n else 0,
        "questions_with_sql_retry": sum(1 for r in records if r["sql_errors"]),
    }
    return summary, records


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--variant", default="v3", choices=sorted(agent.PROMPTS))
    ap.add_argument("--limit", type=int)
    ap.add_argument("--out")
    a = ap.parse_args()
    if not Path(a.db).exists():
        build(a.db)
    summary, records = evaluate(a.db, variant=a.variant, limit=a.limit)
    print(json.dumps(summary, indent=2))
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps({"summary": summary, "records": records}, indent=2, default=str))


if __name__ == "__main__":
    main()
