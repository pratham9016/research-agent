"""Tests for the exact numbers and the answer checks. They use the real data/financials.csv."""
import json

import pytest
from test_agent import final, scripted, tool_call

from agent import agent, tools
from agent.checks import missing_facts, unverified_numbers, wrong_winner
from agent.financials import find_metrics, question_plan

HARD = ("Compare NVDA and apple R&D expenses and net income between their FY 2025 & FY 2026 10-k filings "
        "and tell me which stock had higher percentage gain?")


# ------------------------------------------------------------ get_financials
@pytest.mark.parametrize("companies,metrics,start,end,expected", [
    ("AMD", "revenue", None, 2025, "FY2025 $34.64 billion"),
    ("Nvidia", "R&D", 2025, "2026", "FY2025 $12.91 billion, FY2026 $18.50 billion, up 43.23%"),
    ("MSFT", "Intelligent Cloud revenue", 2025, 2026, "FY2025 $106.27 billion, FY2026 $137.79 billion, up 29.67%"),
    (["META"], ["revenue"], 2024, 2025, "up 22.17%"),
    ("HOOD", "net_income", 2023, 2024, "FY2023 -$541.0 million, FY2024 $1.41 billion, up $1.95 billion"),  # no % from a loss
    ("META", "revenue", None, 2026, "no FY2026 number"),
])
def test_get_financials(companies, metrics, start, end, expected):
    assert expected in " ".join(tools.get_financials(companies, metrics, start, end)["facts"])


def test_get_financials_errors():
    assert "error" in tools.get_financials("NFLX", "revenue")
    assert "search_filings" in tools.get_financials("NVDA", "data center revenue")["error"]


# ---------------------------------------------------------- reading questions
@pytest.mark.parametrize("question", [
    "What is Azure revenue in 2026?",               # a number we don't have must never become total revenue
    "What was NVDA's data center revenue in FY 2026?",
    "What was Apple's revenue in China in 2026?",
    "What was Microsoft's quarterly revenue?",
    "How does Robinhood earn revenue?",
    "What does Tesla say about research on batteries?",
    "Who is the CEO of AMD?",
    "What was Netflix's revenue in 2025?",
])
def test_no_plan_when_we_do_not_have_the_number(question):
    assert question_plan(question) is None


def test_plan_for_the_hard_question():
    assert question_plan(HARD) == {"companies": "NVDA, AAPL", "metrics": "research_and_development, net_income",
                                   "start_year": 2025, "end_year": 2026}


def test_two_segments_share_one_word():
    assert find_metrics("government and commercial revenue", ["PLTR"]) == ["segment: Government", "segment: Commercial"]


# ------------------------------------------------------------- answer checks
def log(result):
    return [{"name": "t", "result": result}]


def test_unverified_numbers():
    tool_log = log({"facts": ["AMD total revenue: FY2025 $34.64 billion, up 34.34% ($8.85 billion)."]})
    good = "In FY 2025 AMD made $34.6 billion on December 27, 2025, up 34%. [AMD, 2026, MD&A]\n1. Done"
    assert unverified_numbers(good, "", tool_log) == []
    assert unverified_numbers("AMD made $14.6 billion, up 51%.", "", tool_log) == ["$14.6 billion", "51%"]


def test_table_numbers_can_be_written_in_billions():
    assert unverified_numbers("It was $94.83 billion.", "", log({"text": "Total $ 94,827 $ 97,690"})) == []


def test_missing_facts():
    fact = "AMD total revenue: FY2025 $34.64 billion."
    assert missing_facts("It was $34.6 billion", [fact]) == []
    assert missing_facts("It was $34,639 million", [fact]) == []
    assert missing_facts("It was $14.6 billion", [fact]) == [fact]


def test_wrong_winner():
    assert wrong_winner("NVDA grew more than AAPL.", ["AAPL"], ["NVDA"])
    assert not wrong_winner("AAPL grew more than NVDA.", ["AAPL"], ["NVDA"])


# ------------------------------------------------------- the loop as a whole
def test_model_that_invents_numbers_is_corrected():
    # real failure from the demo video: it called compare_stocks and invented R&D and net income
    bad = final("NVDA's R&D decreased from $2.43 billion to $1.93 billion.")
    out = agent.run_agent(HARD, chat_fn=scripted(bad, bad, bad))
    assert out["written_by"] == "code" and "$2.43" not in out["answer"]
    for number in ("43.23%", "32.46%", "64.75%", "18.00%"):
        assert number in out["answer"]
    assert out["tool_calls"][0]["by"] == "code"


def test_good_answer_from_the_model_is_kept():
    call = tool_call("get_financials", companies="AMD", metrics="revenue", end_year=2025)
    out = agent.run_agent("What is AMDs revenue in FY 2025?", chat_fn=scripted(call, final("It was $34.64 billion.")))
    assert out["answer"] == "It was $34.64 billion." and out["written_by"] == "model" and len(out["tool_calls"]) == 1


def test_wrong_winner_is_corrected(prices_two):
    q = "Which stock moved more from 2025-01-01 to 2025-01-31, AMD or NVDA?"
    bad = final("AMD moved more than NVDA, by 12 points.")
    out = agent.run_agent(q, chat_fn=scripted(bad, bad, bad))
    assert "NVDA moved more" in out["answer"]


def test_unconfirmed_number_without_data_is_not_shown(monkeypatch):
    hit = {"ticker": "MSFT", "year": 2026, "section": "MD&A", "text": "Azure grew 41%"}
    monkeypatch.setattr(tools, "_retrieve", lambda *a: [hit])
    call = tool_call("search_filings", query="azure", ticker="MSFT")
    out = agent.run_agent("How fast did Azure grow?", chat_fn=scripted(call, final("Azure grew 77%."), final("77%")))
    assert out["stopped"] == "unverified" and "77" not in out["answer"]
    out = agent.run_agent("How fast did Azure grow?", chat_fn=scripted(call, final("Azure grew 41%.")))
    assert out["answer"] == "Azure grew 41%."


def test_only_the_newest_search_is_kept(monkeypatch):
    hit = {"ticker": "MSFT", "year": 2026, "section": "MD&A", "text": "words"}
    monkeypatch.setattr(tools, "_retrieve", lambda *a: [hit])
    calls = [tool_call("search_filings", query=q, ticker="MSFT") for q in ("a", "b")]
    out = agent.run_agent("What does Microsoft sell?", chat_fn=scripted(*calls, final("ok")))
    contents = [m["content"] for m in out["messages"] if m["role"] == "tool"]
    assert "removed" in contents[0] and json.loads(contents[1])["results"]


@pytest.fixture
def prices_two(tmp_path, monkeypatch):
    p = tmp_path / "prices.csv"
    p.write_text("date,ticker,open,close,volume\n2025-01-02,NVDA,1,100,1\n2025-01-06,NVDA,1,90,1\n"
                 "2025-01-02,AMD,1,50,1\n2025-01-06,AMD,1,51,1\n")
    monkeypatch.setattr(tools, "PRICES_CSV", p)


# ------------------------------------------------- right number, wrong subject
def test_netflix_question_never_gets_another_companys_number():
    # real failure: "Netflix's revenue in 2025 was $4.48 billion" (that is Palantir's)
    call = tool_call("get_financials", companies="PLTR", metrics="revenue", end_year=2025)
    lie = final("Netflix's revenue in 2025 was $4.48 billion.")
    out = agent.run_agent("What was Netflix's revenue in 2025?", chat_fn=scripted(call, lie, lie))
    assert "error" in out["tool_calls"][0]["result"] and "4.48" not in out["answer"]


def test_azure_question_never_gets_microsofts_total():
    # real failure: "Azure revenue grew by 17.79%" (that is all of Microsoft)
    call = tool_call("get_financials", companies="MSFT, Azure", metrics="revenue growth", start_year=2025, end_year=2026)
    lie = final("Azure grew 17.79%.")
    out = agent.run_agent("How fast did Azure and other cloud services revenue grow in Microsoft's fiscal 2026?",
                          chat_fn=scripted(call, lie, lie))
    assert "search_filings" in out["tool_calls"][0]["result"]["error"] and "17.79" not in out["answer"]


def test_questions_about_all_companies_still_work():
    call = tool_call("get_financials", companies="NVDA, AMD", metrics="revenue", end_year=2025)
    out = agent.run_agent("Which companies grew the most?", chat_fn=scripted(call, final("NVDA")))
    assert "facts" in out["tool_calls"][0]["result"]


def test_invented_names_are_not_shown(monkeypatch):
    # real failure: invented a founder of Palantir
    hit = {"ticker": "PLTR", "year": 2026, "section": "Risk Factors", "text": "Stephen Cohen, Alexander Karp, and Peter Thiel"}
    monkeypatch.setattr(tools, "_retrieve", lambda *a: [hit])
    call = tool_call("search_filings", query="founders", ticker="PLTR")
    bad = final("Peter Thiel and Nathan Gettelman.")
    out = agent.run_agent("Who founded Palantir?", chat_fn=scripted(call, bad, bad))
    assert out["stopped"] == "unverified"
    out = agent.run_agent("Who founded Palantir?", chat_fn=scripted(call, final("Alex Karp, Stephen Cohen and Peter Thiel.")))
    assert out["stopped"] == "answered"


def test_the_word_none_counts_as_no_year():
    assert "facts" in tools.get_financials("NVDA", "revenue", "None", "2026")
