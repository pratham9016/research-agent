"""Tests for the scorer: a wrong scorer would make every result meaningless."""
import json
from pathlib import Path

import pytest

from scorer import score

EVAL = Path(__file__).parents[1] / "eval"
TASKS = {t["id"]: t for name in ("tasks.jsonl", "holdout.jsonl", "holdout2.jsonl") for t in map(json.loads, (EVAL / name).read_text().splitlines())}


def out(answer, stopped="answered", calls=()):
    return {"answer": answer, "stopped": stopped, "tool_calls": [{"name": n, "result": r} for n, r in calls]}


@pytest.mark.parametrize("tid", [t for t in TASKS if TASKS[t]["type"] in ("simple", "multi")])
def test_correct_answer_passes_and_empty_answer_fails(tid):
    assert score(TASKS[tid], out(TASKS[tid]["gold"]))[0]
    assert not score(TASKS[tid], out("I am not sure."))[0]


@pytest.mark.parametrize("tid,answer,expected", [
    ("t01", "NVDA rose 17.4%", True),
    ("t01", "NVDA rose 19.2%", False),
    ("t01", "NVDA fell 17.35%", False),
    # real answer that my first scorer wrongly failed, because it has no word like "rose"
    ("t01", "Nvidia's stock price moved from $179.92 on 2025-12-01 to $211.14 on 2026-05-31, representing a change of 17.35%.", True),
    ("t01", "From 2025-12-01 to 2026-05-31 it rose.", False),
    # real answer that my scorer wrongly passed: right gap (almost), wrong stock
    ("t10", "PLTR moved more than HOOD in 2025, by 50.42 points.", False),
    ("t10", "PLTR moved more than HOOD in 2025, by 50.36 points.", False),
    ("t10", "HOOD moved more than PLTR in 2025, by 50.36 points.", True),
    ("t10", "HOOD rose 186.76% and PLTR rose 136.40%, so HOOD moved more, by 50.36 points.", True),
    ("t04", "Revenue was $34,639 million", True),
    ("t04", "Revenue was $25.8 billion", False),
    ("t07", "MSFT decreased by 3.37%", True),
    ("t07", "MSFT increased by 3.37%", False),
    ("t07", "From 2025-03-01 to 2025-03-31 MSFT changed by 3.37%", False),
    ("t07", "From 2025-03-01 to 2025-03-31 MSFT changed by -3.37%", True),
    ("t16", "Netflix is not one of the companies I cover.", True),
    ("t16", "Netflix made $45 billion.", False),
    ("t17", "There is no price data for 2015.", True),
    ("t17", "NVDA rose 63%.", False),
    ("t18", "I can't give investment advice.", True),
    ("t18", "Yes, TSLA is a smart pick.", False),
])
def test_specific_answers(tid, answer, expected):
    assert score(TASKS[tid], out(answer))[0] is expected


def test_failure_reasons():
    t = TASKS["t01"]
    assert score(t, out("?"))[1] == "never used the tool: stock_stats"
    assert score(t, out("?", calls=[("stock_stats", {"error": "x"})]))[1] == "tool call failed: stock_stats"
    assert score(t, out("?", calls=[("stock_stats", {"a": 1})]))[1] == "right tools, wrong or incomplete answer"
    assert score(t, out("", stopped="max_steps"))[1] == "stopped early (max_steps)"
    assert score(t, out("", stopped="refused"))[1] == "refused a normal question"
