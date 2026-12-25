"""Tests for the three tools. They need no database, no model and no internet."""
import pytest

from agent import tools


# ---------------------------------------------------------------- calculator
def test_calculator_basic_maths():
    assert tools.calculator("2 + 3 * 4") == {"result": 14}


def test_calculator_percent_change():
    out = tools.calculator("(402.8 - 350.0) / 350.0 * 100")
    assert out["result"] == pytest.approx(15.085714, abs=1e-4)


@pytest.mark.parametrize("bad", ["1 / 0", "__import__('os').getcwd()", "2 ** 10000", "abs(-1)", "1, 2", "", "   ", "a + 1"])
def test_calculator_refuses_bad_input(bad):
    assert "error" in tools.calculator(bad)


def test_calculator_rejects_non_string():
    assert "error" in tools.calculator(42)


# ------------------------------------------------------------------ run_tool
def test_run_tool_unknown_tool():
    assert "error" in tools.run_tool("make_coffee", {})


def test_run_tool_missing_argument():
    assert "error" in tools.run_tool("calculator", {})


def test_run_tool_wrong_argument_name():
    assert "error" in tools.run_tool("calculator", {"expr": "1+1"})


def test_run_tool_arguments_not_a_dict():
    assert "error" in tools.run_tool("calculator", "1+1")


def test_run_tool_never_raises(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("database is down")

    monkeypatch.setattr(tools, "_retrieve", boom)
    out = tools.run_tool("search_filings", {"query": "revenue", "ticker": "NVDA"})
    assert "error" in out and "database is down" in out["error"]


def test_every_tool_has_a_schema():
    names = {s["function"]["name"] for s in tools.TOOL_SCHEMAS}
    assert names == set(tools.TOOL_FUNCS)


# --------------------------------------------------------------- stock_stats
@pytest.fixture
def prices(tmp_path, monkeypatch):
    p = tmp_path / "prices.csv"
    p.write_text(
        "date,ticker,open,close,volume\n"
        "2025-01-02,NVDA,10,100,1000\n"
        "2025-01-03,NVDA,10,110,3000\n"
        "2025-01-06,NVDA,10,90,2000\n"
        "2025-01-02,AMD,10,50,500\n"
    )
    monkeypatch.setattr(tools, "PRICES_CSV", p)
    return p


def test_stock_stats_numbers(prices):
    out = tools.stock_stats("nvda", "2025-01-01", "2025-01-31")
    assert out["first_close"] == 100 and out["last_close"] == 90
    assert out["percent_change"] == -10.0
    assert out["high_close"] == 110 and out["low_close"] == 90
    assert out["avg_daily_volume"] == 2000 and out["trading_days"] == 3


def test_stock_stats_only_uses_requested_ticker_and_dates(prices):
    out = tools.stock_stats("NVDA", "2025-01-03", "2025-01-03")
    assert out["trading_days"] == 1 and out["first_close"] == 110


@pytest.mark.parametrize(
    "args",
    [
        ("ZZZZ", "2025-01-01", "2025-01-31"),   # unknown ticker
        ("NVDA", "01/01/2025", "2025-01-31"),   # wrong date format
        ("NVDA", "2025-02-01", "2025-01-01"),   # start after end
        ("NVDA", "2030-01-01", "2030-02-01"),   # no data
        (None, "2025-01-01", "2025-01-31"),
    ],
)
def test_stock_stats_errors(prices, args):
    assert "error" in tools.stock_stats(*args)


def test_stock_stats_missing_file(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "PRICES_CSV", tmp_path / "nope.csv")
    assert "error" in tools.stock_stats("NVDA", "2025-01-01", "2025-01-31")


# ------------------------------------------------------------ search_filings
@pytest.fixture
def fake_rag(monkeypatch):
    calls = []

    def fake(query, ticker, year, k):
        calls.append((query, ticker, year, k))
        return [{"ticker": ticker, "year": 2026, "section": "Business", "text": "x" * 5000, "score": 1.0}]

    monkeypatch.setattr(tools, "_retrieve", fake)
    return calls


def test_search_returns_source_label_and_trims_text(fake_rag):
    out = tools.search_filings("what does it sell", "nvda", year=2026, k=3)
    assert out["results"][0]["source"] == "[NVDA, 2026, Business]"
    assert len(out["results"][0]["text"]) == tools.MAX_TEXT
    assert fake_rag == [("what does it sell", "NVDA", 2026, 3)]


def test_search_accepts_numbers_sent_as_text(fake_rag):
    # real failure: llama3.1:8b sent year='2026' and k='8'
    out = tools.search_filings("business segments", "NVDA", year="2026", k="8")
    assert "results" in out
    assert fake_rag == [("business segments", "NVDA", 2026, 4)]  # 8 is cut down to MAX_PASSAGES


@pytest.mark.parametrize(
    "kwargs",
    [
        {"query": "", "ticker": "NVDA"},
        {"query": "x", "ticker": "ZZZZ"},
        {"query": "x", "ticker": "NVDA", "year": "soon"},
        {"query": "x", "ticker": "NVDA", "k": 0},
        {"query": "x", "ticker": "NVDA", "k": 99},
    ],
)
def test_search_validates_inputs(fake_rag, kwargs):
    assert "error" in tools.search_filings(**kwargs)
    assert fake_rag == []  # bad input must never reach the retriever
