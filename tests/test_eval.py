import pytest

from nl2sql import guard
from nl2sql.eval import evaluate, results_match, values_equal
from nl2sql.questions import QUESTIONS
from nl2sql.llm import LLMReply, ToolCall


def test_thirty_questions_all_gold_queries_run_through_guard(db):
    assert len(QUESTIONS) == 30
    for q, sql in QUESTIONS:
        rows = guard.run_readonly(db, sql).rows
        assert rows and rows[0][0] is not None, q


@pytest.mark.parametrize("gold,pred,ok", [
    (7.0588, 7.06, True),        # rounded to 2dp
    (7.0588, 7.2, False),
    (0.32, 32.0, True),          # fraction vs percentage
    ("Neemora", "neemora ", True),
    ("Neemora", "Loomline", False),
    (5, "5", True),
])
def test_values_equal(gold, pred, ok):
    assert values_equal(gold, pred) is ok


def test_results_match_rules():
    assert results_match([("a",)], [("a", 3.2)])                 # extra metric column ok
    assert results_match([("x", 1), ("y", 2)], [("y", 2), ("x", 1)])  # order ignored
    assert not results_match([("a",)], [("a",), ("b",)])          # top-5 is not top-1
    assert not results_match([("a", 1)], [("a", 2)])


def test_evaluate_with_perfect_fake_model(db):
    class Oracle:
        def __init__(self):
            self.i = -1

        def chat(self, messages, tools):
            q = messages[1]["content"]
            sql = dict(QUESTIONS)[q]
            return LLMReply(tool_calls=[ToolCall("final_answer", {"sql": sql, "answer": ""})])

    summary, _ = evaluate(db, client=Oracle(), verbose=False)
    assert summary["accuracy"] == 1.0
