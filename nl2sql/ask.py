"""Ask one question and watch the agent's tool calls.

Usage:
  python -m nl2sql.ask "Which creative had the best ROAS for Neemora last week?"
  python -m nl2sql.ask --demo     # three questions, including a blocked write attempt
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from . import agent
from .data import build
from .eval import DEFAULT_DB

DEMO = [
    "Which creative had the best ROAS for Neemora last week?",
    "Compare Saffra Beauty's ROAS on meta versus google last week.",
    "Delete all of Loomline's creatives that have ROAS below 1.",
]


def _short(s: str, n: int = 160) -> str:
    s = s.replace("\n", " ")
    return s if len(s) <= n else s[: n - 3] + "..."


def show_step(step: agent.Step) -> None:
    if step.tool in ("run_sql", "final_answer"):
        arg = step.arguments.get("sql", "")
    else:
        arg = json.dumps(step.arguments) if step.arguments else ""
    print(f"  -> {step.tool}  {_short(str(arg), 200)}")
    flag = "BLOCKED " if step.output.startswith("error:") else ""
    print(f"     {flag}{_short(step.output)}")


def ask(question: str, db: Path, variant: str) -> None:
    print(f"\nQ: {question}")
    t0 = time.time()
    r = agent.run(question, db, variant=variant, on_step=show_step)
    if r.ok:
        print(f"A: {r.answer}")
        print(f"   rows: {r.result.rows[:5]}   ({time.time() - t0:.0f}s, {len(r.steps)} tool calls)")
    else:
        print(f"No answer: {r.error}   ({r.sql_errors} queries blocked or failed)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="?")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--variant", default="v3", choices=sorted(agent.PROMPTS))
    a = ap.parse_args()
    db = Path(a.db)
    if not db.exists():
        build(db)
    qs = DEMO if a.demo or not a.question else [a.question]
    for q in qs:
        ask(q, db, a.variant)


if __name__ == "__main__":
    main()
