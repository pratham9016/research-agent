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
        "2025-01-06,AMD,10,51,500\n"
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
    out = tools.stock_stats("NVDA", "2025-01-03", "2025-01-05")
    assert out["trading_days"] == 1 and out["first_close"] == 110


@pytest.mark.parametrize(
    "args",
    [
        ("ZZZZ", "2025-01-01", "2025-01-31"),   # unknown ticker
        ("NVDA", "01/01/2025", "2025-01-31"),   # wrong date format
        ("NVDA", "2025-02-01", "2025-01-01"),   # start after end
        ("NVDA", "2025-01-03", "2025-01-03"),   # same day: always 0% (real failure in the evals)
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
        return [{"ticker": ticker, "year": 2026, "section": "Business", "text": "x\n" * 5000, "score": 1.0}]

    monkeypatch.setattr(tools, "_retrieve", fake)
    return calls


def test_search_returns_source_label_and_trims_text(fake_rag):
    out = tools.search_filings("what does it sell", "nvda", fiscal_year=2026)
    assert out["results"][0]["source"] == "[NVDA, 2026, Business]"
    assert len(out["results"][0]["text"]) == tools.MAX_TEXT
    assert fake_rag == [("what does it sell", "NVDA", 2026, 4)]


def test_search_accepts_numbers_sent_as_text(fake_rag):
    # real failure: llama3.1:8b sent year='2026'
    out = tools.search_filings("business segments", "NVDA", fiscal_year="2026")
    assert "results" in out
    assert fake_rag == [("business segments", "NVDA", 2026, 4)]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"query": "", "ticker": "NVDA"},
        {"query": "x", "ticker": "ZZZZ"},
        {"query": "x", "ticker": "NVDA", "fiscal_year": "soon"},
    ],
)
def test_search_validates_inputs(fake_rag, kwargs):
    assert "error" in tools.search_filings(**kwargs)
    assert fake_rag == []  # bad input must never reach the retriever


@pytest.mark.parametrize("ticker,fiscal_year,filed", [
    ("AMD", 2025, 2026),   # December year end: filed early the next year
    ("AMD", 2024, 2025),
    ("NVDA", 2026, 2026),  # January year end: filed the same year
    ("AAPL", 2025, 2025),
    ("TSLA", 2026, 2026),  # not filed yet, so use the newest we have
    ("MSFT", 2020, 2025),  # too old, so use the oldest we have
])
def test_fiscal_year_picks_the_right_filing(fake_rag, ticker, fiscal_year, filed):
    # real failure: asked for AMD's FY 2025 revenue, the agent searched the 2025 filing
    tools.search_filings("revenue", ticker, fiscal_year=fiscal_year)
    assert fake_rag[0][2] == filed


def test_calculator_explains_that_it_needs_numbers():
    for bad in ["(x - y) / y * 100", "search_filings(query='revenue') * 2"]:
        assert "only takes numbers" in tools.calculator(bad)["error"]


def test_compare_stocks(prices):
    out = tools.compare_stocks("nvda", "AMD", "2025-01-01", "2025-01-31")
    assert out["percent_change"] == {"NVDA": -10.0, "AMD": 2.0}
    assert out["moved_more"] == "NVDA" and out["gap_in_points"] == 12.0


def test_compare_stocks_errors(prices):
    assert "error" in tools.compare_stocks("NVDA", "ZZZZ", "2025-01-01", "2025-01-31")
    assert "error" in tools.compare_stocks("NVDA", "NVDA", "2025-01-01", "2025-01-31")


def test_wrong_argument_names_error_lists_the_right_ones():
    # real failure: the model called search_filings(id="HOOD") six times
    assert "query, ticker, fiscal_year" in tools.run_tool("search_filings", {"id": "HOOD"})["error"]


def test_calculator_schema_has_no_example_numbers():
    # real failure: the model copied "(402.8 - 350.0) / 350.0 * 100" from the description
    # and told the user META had moved 15.09%
    schema = next(t for t in tools.TOOL_SCHEMAS if t["function"]["name"] == "calculator")
    assert not any(ch.isdigit() for ch in str(schema))
