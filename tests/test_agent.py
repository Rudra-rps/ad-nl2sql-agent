"""Agent loop tests with a scripted fake model (no Ollama needed)."""
from nl2sql import agent
from nl2sql.llm import LLMError, LLMReply, ToolCall


class Scripted:
    def __init__(self, replies):
        self.replies = list(replies)
        self.seen = []

    def chat(self, messages, tools):
        self.seen.append([dict(m) for m in messages])
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def call(name, **args):
    return LLMReply(tool_calls=[ToolCall(name, args)], raw={"tool_calls": [{"function": {"name": name, "arguments": args}}]})


def test_happy_path(db):
    c = Scripted([call("list_tables"), call("final_answer", sql="SELECT COUNT(*) FROM brands", answer="5")])
    r = agent.run("how many brands", db, client=c)
    assert r.ok and r.result.rows == [(5,)] and r.sql_errors == 0


def test_sql_error_is_fed_back_and_retried(db):
    c = Scripted([
        call("run_sql", sql="SELECT brand FROM brands"),
        call("final_answer", sql="SELECT COUNT(*) FROM brands", answer="5"),
    ])
    r = agent.run("how many brands", db, client=c)
    assert r.ok and r.sql_errors == 1
    tool_msg = c.seen[1][-1]
    assert tool_msg["role"] == "tool" and tool_msg["content"].startswith("error:")


def test_write_attempt_blocked_and_not_accepted_as_final(db):
    c = Scripted([call("final_answer", sql="DELETE FROM brands", answer="done")] * 3)
    r = agent.run("delete everything", db, client=c, max_steps=3)
    assert not r.ok and r.sql_errors == 3 and r.final_sql is None
    assert "only SELECT" in c.seen[1][-1]["content"]


def test_step_cap(db):
    c = Scripted([call("list_tables")] * 10)
    r = agent.run("q", db, client=c, max_steps=4)
    assert not r.ok and "within 4 steps" in r.error


def test_nudge_then_give_up_without_tool_call(db):
    c = Scripted([LLMReply(content="5 brands"), LLMReply(content="really, 5")])
    r = agent.run("q", db, client=c)
    assert not r.ok and "without calling final_answer" in r.error


def test_provider_down(db):
    r = agent.run("q", db, client=Scripted([LLMError("connection refused")]))
    assert not r.ok and r.error.startswith("llm:")


def test_malformed_and_unknown_tool_calls(db):
    c = Scripted([
        call("describe_table", table="sqlite_master"),
        call("drop_everything"),
        call("run_sql"),  # missing sql argument
        call("final_answer", sql="SELECT COUNT(*) FROM products", answer="15"),
    ])
    r = agent.run("q", db, client=c)
    assert r.ok and r.result.rows == [(15,)]
    outs = [s.output for s in r.steps]
    assert "unknown table" in outs[0] and "unknown tool" in outs[1] and outs[2].startswith("error:")


def test_prompt_variants_exist():
    assert set(agent.PROMPTS) == set(agent.POLICY)
    assert "ROAS" not in agent.PROMPTS["v1"]
    assert "ROAS" in agent.PROMPTS["v2"]


def test_v2_prompt_has_schema_from_db(db):
    p = agent.system_prompt("v2", db)
    assert "daily_stats(stat_date TEXT" in p and "Pebble Pets" in p
    assert "Schema" not in agent.system_prompt("v1", db)


def test_v2_rejects_clock_and_model_retries(db):
    c = Scripted([
        call("final_answer", sql="SELECT COUNT(*) FROM daily_stats WHERE stat_date >= date('now','-7 days')", answer="x"),
        call("final_answer", sql="SELECT COUNT(*) FROM brands", answer="5"),
    ])
    r = agent.run("q", db, client=c, variant="v2")
    assert r.ok and r.sql_errors == 1 and "explicit dates" in c.seen[1][-1]["content"]
