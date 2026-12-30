"""Summarize saved eval runs as a markdown table with failure categories.

Usage: python -m nl2sql.report results/v1_run1.json results/v2_run1.json results/v3_run1.json
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter

_ID_EQ = re.compile(r"(?:\b\w+\.)?\b(\w+_id)\s*=\s*(?:\b\w+\.)?\b(\w+_id)\b", re.IGNORECASE)


def classify(rec: dict) -> str | None:
    if rec["correct"]:
        return None
    if rec["error"]:
        return "no final answer (step cap)" if "steps" in rec["error"] else "error"
    sql = rec["final_sql"] or ""
    if re.search(r"'now'|current_(date|time)", sql, re.IGNORECASE):
        return "read the machine clock"
    if any(a.lower() != b.lower() for a, b in _ID_EQ.findall(sql)):
        return "wrong join key"
    return "other wrong result"


def main(paths):
    runs = [json.load(open(p)) for p in paths]
    cats = sorted({c for r in runs for rec in r["records"] if (c := classify(rec))})
    head = ["", *[r["summary"]["variant"] for r in runs]]
    rows = [
        ["correct (of 30)", *[str(r["summary"]["correct"]) for r in runs]],
        ["accuracy", *[f"{r['summary']['accuracy']:.1%}" for r in runs]],
        ["avg tool calls", *[str(r["summary"]["avg_steps"]) for r in runs]],
    ]
    counts = [Counter(classify(rec) for rec in r["records"]) for r in runs]
    rows += [[f"fail: {c}", *[str(cn.get(c, 0)) for cn in counts]] for c in cats]
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(r) + " |" for r in rows]
    print("\n".join(out))


if __name__ == "__main__":
    main(sys.argv[1:])
