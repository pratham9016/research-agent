"""Tests for the logger and the friendly Ollama errors. No Ollama needed."""
import pytest
import requests
from test_agent import final, scripted, tool_call

from agent import agent, config, logger


@pytest.fixture
def log_file(tmp_path, monkeypatch):
    path = tmp_path / "logs" / "runs.jsonl"
    monkeypatch.setattr(config, "LOG_FILE", path)
    return path


def test_run_is_saved_and_read_back(log_file):
    fake = scripted(tool_call("calculator", expression="1/0"), tool_call("calculator", expression="2+2"), final("4"))
    out = agent.run_agent("what is 2+2?", chat_fn=fake)
    logger.log_run("what is 2+2?", out, 1.23)
    (run,) = logger.read_runs()
    assert run["question"] == "what is 2+2?" and run["answer"] == "4" and run["seconds"] == 1.2
    assert [t["ok"] for t in run["tool_calls"]] == [False, True]


def test_runs_are_added_not_overwritten(log_file):
    out = agent.run_agent("Should I buy TSLA?", chat_fn=scripted())
    logger.log_run("a", out, 0)
    logger.log_run("b", out, 0)
    assert [r["question"] for r in logger.read_runs()] == ["a", "b"]


def test_no_log_file_yet(log_file):
    assert logger.read_runs() == []


def test_ollama_not_running_gives_a_clear_message(monkeypatch):
    def refuse(*a, **k):
        raise requests.exceptions.ConnectionError("refused")

    monkeypatch.setattr(requests, "post", refuse)
    with pytest.raises(agent.OllamaError, match="isn't running"):
        agent.chat([])
