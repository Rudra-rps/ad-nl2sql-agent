"""Tool-calling NL-to-SQL agent loop.

The model only proposes. Deterministic code decides: every SQL string goes
through guard.run_readonly, the loop has a hard step cap, and the final answer
is the result of re-running the model's final SQL, not the model's prose.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from . import guard
from .data import REFERENCE_DATE
from .llm import LLMError, OllamaClient

MAX_STEPS = 8

TOOLS = [
    {"type": "function", "function": {
        "name": "list_tables",
        "description": "List the tables in the ad-performance database.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "describe_table",
        "description": "Show a table's columns and 3 example rows.",
        "parameters": {"type": "object", "properties": {"table": {"type": "string"}}, "required": ["table"]}}},
    {"type": "function", "function": {
        "name": "run_sql",
        "description": "Run one read-only SQLite SELECT query and see up to 50 rows.",
        "parameters": {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]}}},
    {"type": "function", "function": {
        "name": "final_answer",
        "description": "Submit the SQL query whose result answers the question, plus a one-sentence answer.",
        "parameters": {"type": "object", "properties": {
            "sql": {"type": "string"}, "answer": {"type": "string"}}, "required": ["sql", "answer"]}}},
]

BASE_PROMPT = f"""You answer questions about ad performance by writing SQLite queries.
Today is {REFERENCE_DATE.isoformat()} ({REFERENCE_DATE.strftime('%A')}).
Use the tools: look at the schema, test your query with run_sql, then call final_answer
with the SQL whose result answers the question. Return only the columns needed to answer.
Never guess numbers; they must come from a query."""

# Added after the first evaluation run (see README, "What failed and what fixed it").
GLOSSARY = """Definitions (use exactly these):
- ROAS = SUM(revenue_inr) / SUM(spend_inr). CTR = SUM(clicks) * 1.0 / SUM(impressions).
  CVR = SUM(purchases) * 1.0 / SUM(clicks). CPA = SUM(spend_inr) / SUM(purchases).
  Always aggregate first, then divide (never average per-day ratios). Multiply integer
  columns by 1.0 before dividing; SQLite integer division truncates to 0.
- Weeks run Monday to Sunday. "Last week" = 2026-12-21 to 2026-12-27.
  "This month" = December 2026 (2026-12-01 to 2026-12-27, the data ends on 2026-12-27).
  "Last N days" = the N days ending 2026-12-27, e.g. last 7 days = 2026-12-21 to 2026-12-27.
- daily_stats.stat_date is TEXT 'YYYY-MM-DD'; compare with BETWEEN 'YYYY-MM-DD' AND 'YYYY-MM-DD'.
- Join path: daily_stats.creative_id -> creatives.product_id -> products.brand_id -> brands.
- Brand and creative names are case-sensitive text; match them exactly."""

PROMPTS = {
    "v1": BASE_PROMPT,
    "v2": BASE_PROMPT + "\n\n" + GLOSSARY,
    "v3": BASE_PROMPT + "\n\n" + GLOSSARY,
}

# Deterministic query policy per variant, so earlier measurements stay reproducible.
# v1: baseline as first measured. v2: + clock rule (and glossary/schema in the prompt).
# v3: + join-key check.
POLICY = {
    "v1": {"allow_clock": True, "check_joins": False},
    "v2": {"allow_clock": False, "check_joins": False},
    "v3": {"allow_clock": False, "check_joins": True},
}


@dataclass
class Step:
    tool: str
    arguments: dict
    output: str


@dataclass
class AgentResult:
    question: str
    final_sql: str | None = None
    answer: str | None = None
    result: guard.QueryResult | None = None
    steps: list[Step] = field(default_factory=list)
    sql_errors: int = 0
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.result is not None and self.error is None


def schema_text(db: Path) -> str:
    """Compact schema read from the database itself, for the v2 system prompt."""
    con = sqlite3.connect(f"file:{db.resolve().as_posix()}?mode=ro", uri=True)
    try:
        lines = []
        for t in sorted(guard.ALLOWED_TABLES):
            cols = con.execute(f"PRAGMA table_info({t})").fetchall()  # allow-listed name
            lines.append(f"{t}(" + ", ".join(f"{c[1]} {c[2]}" for c in cols) + ")")
        for col, t in (("name", "brands"), ("platform", "creatives"), ("format", "creatives")):
            vals = [r[0] for r in con.execute(f"SELECT DISTINCT {col} FROM {t} ORDER BY 1")]
            lines.append(f"{t}.{col} values: {', '.join(vals)}")
    finally:
        con.close()
    return "Schema:\n" + "\n".join(lines)


def system_prompt(variant: str, db: Path) -> str:
    if variant == "v1":
        return PROMPTS["v1"]
    return PROMPTS[variant] + "\n\n" + schema_text(db)


def _describe(db: Path, table: str) -> str:
    if table not in guard.ALLOWED_TABLES:
        return f"error: unknown table {table!r}; tables are {sorted(guard.ALLOWED_TABLES)}"
    con = sqlite3.connect(f"file:{db.resolve().as_posix()}?mode=ro", uri=True)
    try:
        cols = con.execute(f"PRAGMA table_info({table})").fetchall()  # table is allow-listed above
        sample = con.execute(f"SELECT * FROM {table} LIMIT 3").fetchall()
    finally:
        con.close()
    col_txt = ", ".join(f"{c[1]} {c[2]}" for c in cols)
    return f"{table}({col_txt})\nexample rows: {json.dumps(sample)}"


def _format_result(r: guard.QueryResult) -> str:
    out = {"columns": r.columns, "rows": r.rows}
    if r.truncated:
        out["note"] = f"truncated to {guard.MAX_ROWS} rows"
    return json.dumps(out, default=str)


def run(question: str, db: str | Path, client=None, variant: str = "v3",
        max_steps: int = MAX_STEPS, on_step=None) -> AgentResult:
    db = Path(db)
    client = client or OllamaClient()
    res = AgentResult(question=question)
    policy = POLICY[variant]
    messages = [{"role": "system", "content": system_prompt(variant, db)},
                {"role": "user", "content": question}]
    nudged = False
    for _ in range(max_steps):
        try:
            reply = client.chat(messages, TOOLS)
        except LLMError as e:
            res.error = f"llm: {e}"
            return res
        messages.append({"role": "assistant", "content": reply.content,
                         **({"tool_calls": reply.raw.get("tool_calls")} if reply.tool_calls else {})})
        if not reply.tool_calls:
            if nudged:
                res.error = "model stopped without calling final_answer"
                return res
            nudged = True
            messages.append({"role": "user", "content": "Call the final_answer tool with your SQL."})
            continue
        for call in reply.tool_calls:
            args = call.arguments
            if call.name == "list_tables":
                out = ", ".join(sorted(guard.ALLOWED_TABLES))
            elif call.name == "describe_table":
                out = _describe(db, str(args.get("table", "")))
            elif call.name in ("run_sql", "final_answer"):
                sql = str(args.get("sql", ""))
                try:
                    qr = guard.run_readonly(db, sql, **policy)
                    out = _format_result(qr)
                except (guard.QueryRejected, sqlite3.Error) as e:
                    res.sql_errors += 1
                    out = f"error: {e}. Fix the query and try again."
                else:
                    if call.name == "final_answer":
                        res.final_sql, res.answer, res.result = guard.validate(sql, **policy), str(args.get("answer", "")), qr
                        res.steps.append(Step(call.name, args, out))
                        if on_step:
                            on_step(res.steps[-1])
                        return res
            else:
                out = f"error: unknown tool {call.name!r}"
            res.steps.append(Step(call.name, args, out))
            if on_step:
                on_step(res.steps[-1])
            messages.append({"role": "tool", "content": out, "tool_name": call.name})
    res.error = f"no final answer within {max_steps} steps"
    return res
