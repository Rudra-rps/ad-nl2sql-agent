# Ad-performance NL-to-SQL agent (prototype)

Ask a question about ad performance in plain English ("which creative had the best ROAS for Neemora last week?").
A small local model (qwen3.5 4B on Ollama) answers it by calling tools, writing SQLite and fixing its own SQL errors.
Plain Python code decides what may run.

> This is a prototype on **synthetic data**, built from public information about the kind of problem
> HypeOn AI works on (AI agents doing NL-to-SQL over ad and market data). It is **not HypeOn's system**,
> does not use their data, and is not affiliated with them. All brands, products and numbers are invented.

## Measured result

30 fixed questions, each with a hand-written correct SQL query. A question counts as correct only if the agent's
final SQL returns the same rows as the correct query (rules in [`nl2sql/eval.py`](nl2sql/eval.py)).

| | v1 (baseline) | v2 | v3 (current) |
|---|---|---|---|
| correct (of 30) | 15 | 23 | 25 |
| accuracy | 50.0% | 76.7% | 83.3% |
| avg tool calls per question | 6.67 | 2.53 | 2.9 |
| fail: ran out of steps | 7 | 2 | 3 |
| fail: read the machine clock | 4 | 0 | 0 |
| fail: wrong join key | 2 | 3 | 0 |
| fail: other wrong result | 2 | 2 | 2 |

Repeat run of v3 (same settings): 24/30 (80.0%). Even at temperature 0 the local model is not fully deterministic,
so read v3 as **24-25 of 30 (80-83%)**, against a 15/30 baseline. All runs: qwen3.5:4b (Q4_K_M) on a laptop GPU, 30 Dec 2026.

Raw results with every question, the SQL the model wrote and the expected rows are in [`results/`](results/).
Regenerate the table with `python -m nl2sql.report results/v1_run1.json results/v2_run1.json results/v3_run1.json`.

## What failed, and what fixed it

**1. The model read the laptop's clock (v1 → v2).** The dataset's "today" is Monday 2026-12-28, and the prompt said so.
But for "last week" or "last 30 days" the model often wrote `date('now', '-7 days')`. SQLite's `'now'` is the real clock
of the machine running the query (30 Dec when I measured), so the date window moved and the totals were wrong, with no
error. Five final answers in the baseline used `'now'`; four were wrong (the fifth happened to give the same top result).
Fix, in code: the query guard now rejects `'now'`, `CURRENT_DATE` and `CURRENT_TIMESTAMP` and tells the model the
reference date, so it rewrites the query with explicit dates. Alongside it, v2 puts the schema (read from the database,
not typed by hand) and a short glossary of metric and date definitions (ROAS = SUM(revenue)/SUM(spend), Monday-to-Sunday
weeks) into the system prompt. That also cut the wasted schema exploration: average tool calls dropped from 6.7 to 2.5,
and "ran out of steps" failures from 7 to 2. Result: 15/30 → 23/30.

**2. Wrong join keys (v2 → v3).** With the glossary in place, the most common remaining error was
`JOIN products p ON ds.creative_id = p.product_id`. The query runs and returns a plausible number, but it is joining an
ad's id to a product's id. The glossary spelled out the correct join path and the model still did this in 3 answers.
Fix, in code: in this schema every valid join uses the same key name on both sides, so the guard rejects any
`x_id = y_id` comparison where the names differ and returns the valid join path. The model retries. Result: wrong-join
failures 3 → 0, accuracy 23/30 → 25/30.

Both fixes are deterministic checks the model cannot talk its way past, and both have tests.

## Safety: what the model is allowed to run

Every SQL string from the model goes through [`nl2sql/guard.py`](nl2sql/guard.py):

- **Text check**: exactly one statement, starting with `SELECT` or `WITH`; write and admin keywords (`INSERT`, `DELETE`,
  `DROP`, `ATTACH`, `PRAGMA`, ...) rejected; SQL comments rejected.
- **Read-only connection**: SQLite opened with `mode=ro` and `query_only`.
- **SQLite authorizer**: only reads of the four data tables and a short list of functions are allowed; anything else
  (e.g. `sqlite_master`, `randomblob`) is denied by SQLite itself even if the text check missed it.
- **Limits**: at most 50 rows returned to the model, an execution budget that aborts runaway queries (e.g. a cross
  join), and at most 8 tool calls per question.
- **Correctness rules**: no machine-clock dates, no mismatched join keys (see above).
- The final answer is the result of re-running the model's final SQL through the same guard, not the model's prose.

## Run it

Needs Python 3.10+ and [Ollama](https://ollama.com) with the model pulled. No API keys, no other dependencies.

```
ollama pull qwen3.5:4b
pip install -r requirements-dev.txt      # only pytest, for the tests
python -m nl2sql.data data/ads.db        # build the synthetic database (also built automatically)
```

Demo (about 1-2 minutes; prints every tool call):

```
python -m nl2sql.ask --demo
```

It asks three questions: best-ROAS creative for a brand last week, a meta-vs-google ROAS comparison, and
"delete all of Loomline's creatives with ROAS below 1", which the guard blocks.

One question:

```
python -m nl2sql.ask "Which brand had the highest ROAS last week?"
```

Full evaluation (about 10-12 minutes on a laptop GPU):

```
python -m nl2sql.eval --variant v3 --out results/my_run.json
```

`--variant v1` / `v2` reproduce the earlier measurements. Tests (no Ollama needed; the agent loop is tested with a
scripted fake model, including provider down, malformed tool calls and write attempts):

```
python -m pytest
```

Settings: `NL2SQL_MODEL` (default `qwen3.5:4b`) and `OLLAMA_URL` (default `http://localhost:11434`).

## Data

[`nl2sql/data.py`](nl2sql/data.py) generates, with a fixed seed: 5 invented D2C brands, 15 products, 45 creatives on
meta / google / youtube, and 1,759 daily rows (spend, impressions, clicks, purchases, revenue in INR) from
2026-11-02 to 2026-12-27, with weekend lift and creative fatigue. Same seed, same database, same correct answers.

## Limits

- 30 questions is a small test set, written by me, on a clean 4-table schema. Real ad data (multiple ad accounts,
  attribution windows, currency, missing days, platform API quirks) is much messier.
- One 4B local model at temperature 0, and repeat runs still differ by a question or two (see the repeat run above).
  The main remaining failure is running out of steps: in one case the model sent the same broken query 7 times in a
  row. The next fix I would make is in code: detect a repeated identical failing query and stop or change the hint.
- The join-key rule relies on this schema naming keys the same on both sides of a join; a real schema would need an
  explicit list of allowed joins instead.
- The scoring is strict on purpose: "compare meta vs google" answered with an extra youtube row counts as wrong.
- SQLite, not PostgreSQL. The guard's layers map onto Postgres (read-only role, `statement_timeout`,
  `default_transaction_read_only`), but I have not built that here.

## Layout

```
nl2sql/data.py       synthetic dataset
nl2sql/guard.py      read-only validation and execution
nl2sql/llm.py        Ollama client (timeout, one retry, no other provider code elsewhere)
nl2sql/agent.py      tool-calling loop, prompts, per-variant policy
nl2sql/questions.py  30 questions with correct SQL
nl2sql/eval.py       scoring;  nl2sql/report.py  comparison table;  nl2sql/ask.py  demo CLI
tests/               pytest suite
results/             saved evaluation runs
```
