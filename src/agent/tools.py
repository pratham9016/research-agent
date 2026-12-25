"""The agent's five tools.

A tool is a normal Python function. Two rules:
1. Check every input yourself. Never trust what the model sends.
2. On a mistake, RETURN {"error": "..."} instead of crashing. The model reads the
   error and can fix its next call. A crash would end the whole run.
"""
import ast
import csv
import inspect
import logging
import operator
import re
import sys
from datetime import date
from pathlib import Path

from . import config, financials
from .config import PRICES_CSV, RAG_SRC, TICKERS

MAX_TEXT = 1600  # characters of each filing passage we hand to the model


# ---------------------------------------------------------------- helpers
def _clean_ticker(ticker):
    """Return an upper-case ticker if it is one of ours, else None."""
    if not isinstance(ticker, str):
        return None
    t = ticker.strip().upper()
    t = config.COMPANY_NAMES.get(t.lower(), t)  # "Nvidia" is fine too
    return t if t in config.TICKERS else None


def _to_int(value):
    """Small models often send numbers as text ("2026"). Turn those into real numbers.
    Anything that isn't a whole number is returned unchanged, so the checks still catch it."""
    if isinstance(value, str) and value.strip().lower() in ("", "none", "null"):
        return None
    if isinstance(value, str) and value.strip().isdecimal():
        return int(value)
    return value


def _bad_ticker(ticker):
    return {"error": f"unknown ticker {ticker!r}. Use one of: {', '.join(config.TICKERS)}"}


# ----------------------------------------------------- tool 1: search_filings
def _use_cpu_for_search_models():
    """Load the two small search models on the CPU. By default they use the GPU, which
    the Ollama model already fills, and the search then crashes with OutOfMemoryError."""
    import rerank
    import retrieve
    from sentence_transformers import CrossEncoder, SentenceTransformer

    if retrieve._model is None:
        retrieve._model = SentenceTransformer(retrieve.MODEL, device="cpu")
    if rerank._ce is None:
        rerank._ce = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2", device="cpu")


def _real_retrieve(query, ticker, year, k):
    """Call the Project 5 retriever (company name stripped + reranker)."""
    if str(RAG_SRC) not in sys.path:
        sys.path.insert(0, str(RAG_SRC))
    logging.getLogger("dotenv").setLevel(logging.ERROR)  # hides "could not parse statement" messages
    # The database password lives in the RAG project's .env, so load it by full path.
    from dotenv import load_dotenv

    load_dotenv(RAG_SRC.parents[1] / ".env")
    _use_cpu_for_search_models()
    from pipeline import retrieve_final  # lives in rag-eval-sec/src/rag

    return retrieve_final(query, ticker, year, k)


_retrieve = _real_retrieve  # tests swap this out so they don't need the database


def _filing_year(ticker, fiscal_year):
    """The filing to search for a fiscal year, kept inside the years we have."""
    filed = fiscal_year + (ticker in config.FILED_NEXT_YEAR)
    return min(max(filed, config.FILING_YEARS[0]), config.FILING_YEARS[1])


def search_filings(query, ticker, fiscal_year=None):
    """Search one company's 10-K filings and return the best matching passages."""
    if not isinstance(query, str) or not query.strip():
        return {"error": "query must be a non-empty string"}
    t = _clean_ticker(ticker)
    if t is None:
        return _bad_ticker(ticker)
    fiscal_year = _to_int(fiscal_year)
    if fiscal_year is not None and (not isinstance(fiscal_year, int) or not 2000 <= fiscal_year <= 2100):
        return {"error": "fiscal_year must be a whole number like 2026, or left out"}
    filed = _filing_year(t, fiscal_year) if fiscal_year is not None else None
    hits = _retrieve(query.strip(), t, filed, config.PASSAGES)
    if not hits:
        return {"results": [], "note": "no passages found; try different words"}
    note = ("Tables list the newest year first or last, so check the column order. "
            "A segment's revenue is only part of the company's total revenue.")
    if filed is not None:
        covers = filed - (t in config.FILED_NEXT_YEAR)
        note = f"This 10-K was filed in {filed} and its newest results are for fiscal year {covers}. " + note
    return {
        "note": note,
        "results": [
            {"source": f"[{h['ticker']}, {h['year']}, {h['section']}]", "text": " ".join(h["text"].split())[:MAX_TEXT]}
            for h in hits
        ]
    }


# ---------------------------------------------------- tool: get_financials
def _as_text(value):
    return ", ".join(map(str, value)) if isinstance(value, list) else str(value or "")


def get_financials(companies, metrics, start_year=None, end_year=None):
    """Exact yearly numbers from the 10-Ks, for one or more companies and metrics."""
    names, wanted = _as_text(companies), _as_text(metrics)
    tickers = financials.find_tickers(names)
    if not tickers:
        return _bad_ticker(names)
    # "segment: Google Cloud" comes from our own code, everything else from the model
    found = []
    for part in re.split(r",(?! Home)", wanted):
        part = part.strip()
        if part.startswith("segment: ") or part in financials.METRICS:
            found.append(part)
        else:
            found += financials.find_metrics(part, tickers) or []
    if not found:
        segments = [f"{s} revenue" for t in tickers for s in financials.SEGMENTS.get(t, {})]
        return {"error": f"no such metric: {wanted!r}. Use: {', '.join(financials.METRICS)}"
                         + (f", {', '.join(segments)}" if segments else "") + ". For anything else use search_filings."}
    start, end = _to_int(start_year) or None, _to_int(end_year) or None
    if any(y is not None and not isinstance(y, int) for y in (start, end)):
        return {"error": "years must be whole numbers like 2025"}
    if start and end and start > end:
        start, end = end, start
    facts, sources = financials.make_facts(tickers, list(dict.fromkeys(found)), start, end)
    if not facts:
        return {"error": f"no numbers found for {names} {wanted}. Was the data made? Run: PYTHONPATH=src python -m agent.get_financials"}
    return {"facts": facts, "sources": sources}


# ------------------------------------------------------- tool 2: stock_stats
def _price_rows(ticker, start, end):
    """Return (rows, error). Rows are this ticker's days between two dates, oldest first."""
    t = _clean_ticker(ticker)
    if t is None:
        return None, _bad_ticker(ticker)
    try:
        d0, d1 = date.fromisoformat(start), date.fromisoformat(end)
    except (TypeError, ValueError):
        return None, {"error": "start and end must be dates written like 2025-01-31"}
    if d0 >= d1:
        return None, {"error": "start must be before end. For a whole year, start on January 1 and end on "
                               "December 31, like 2024-01-01 and 2024-12-31"}

    path = Path(PRICES_CSV)
    if not path.exists():
        return None, {"error": "price data file not found. Run: PYTHONPATH=src python -m agent.get_prices"}
    with path.open(newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["ticker"] == t and d0 <= date.fromisoformat(r["date"]) <= d1]
    if not rows:
        return None, {"error": f"no price rows for {t} between {start} and {end}"}
    return sorted(rows, key=lambda r: r["date"]), None


def stock_stats(ticker, start, end):
    """Price statistics for one stock between two dates (YYYY-MM-DD), using closing prices."""
    rows, error = _price_rows(ticker, start, end)
    if error:
        return error
    closes = [float(r["close"]) for r in rows]
    volumes = [float(r["volume"]) for r in rows]
    change = round((closes[-1] / closes[0] - 1) * 100, 2)
    return {
        "summary": f"{rows[0]['ticker']} stock went {'up' if change >= 0 else 'down'} {abs(change):.2f}%, from ${closes[0]:.2f} on "
                   f"{rows[0]['date']} to ${closes[-1]:.2f} on {rows[-1]['date']}. "
                   f"Highest close ${max(closes):.2f}, lowest close ${min(closes):.2f}.",
        "ticker": rows[0]["ticker"],
        "first_date": rows[0]["date"],
        "last_date": rows[-1]["date"],
        "first_close": round(closes[0], 2),
        "last_close": round(closes[-1], 2),
        "percent_change": change,
        "high_close": round(max(closes), 2),
        "low_close": round(min(closes), 2),
        "avg_daily_volume": int(sum(volumes) / len(volumes)),
        "trading_days": len(rows),
    }


# ---------------------------------------------------- tool 3: compare_stocks
def compare_stocks(ticker_a, ticker_b, start, end):
    """Compare two stocks over the same dates. The maths is done here because the
    small model kept getting it wrong when it had to do the steps itself."""
    a, b = stock_stats(ticker_a, start, end), stock_stats(ticker_b, start, end)
    for result in (a, b):
        if "error" in result:
            return result
    if a["ticker"] == b["ticker"]:
        return {"error": "pick two different tickers"}
    # "moved more" means the bigger move in either direction, so -20% is a bigger move than +5%
    bigger = max(a, b, key=lambda x: abs(x["percent_change"]))
    gap = round(abs(a["percent_change"] - b["percent_change"]), 2)
    return {
        "summary": f"{bigger['ticker']} moved more. {a['ticker']} {a['percent_change']:+.2f}%, {b['ticker']} "
                   f"{b['percent_change']:+.2f}%, a gap of {gap:.2f} points ({a['first_date']} to {a['last_date']}).",
        "first_date": a["first_date"],
        "last_date": a["last_date"],
        "percent_change": {a["ticker"]: a["percent_change"], b["ticker"]: b["percent_change"]},
        "moved_more": bigger["ticker"],
        "gap_in_points": gap,
    }


# -------------------------------------------------------- tool 4: calculator
_BINARY = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
}
_UNARY = {ast.USub: operator.neg, ast.UAdd: operator.pos}


def _eval(node):
    """Evaluate only numbers and basic maths. Anything else is refused, so the
    model can never make this run code (never use eval() on model output)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("exponent too large (the limit is 100)")
        return _BINARY[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_eval(node.operand))
    raise ValueError("only numbers and + - * / ** % ( ) are allowed")


def calculator(expression):
    """Evaluate arithmetic like '(402.8 - 350) / 350 * 100'."""
    if not isinstance(expression, str) or not expression.strip():
        return {"error": "expression must be a non-empty string like '(10 - 8) / 8 * 100'"}
    if re.search(r"[A-Za-z_]{2,}|\b[A-Za-z]\b", expression):
        return {"error": "the calculator only takes numbers, not names or other tools. First get the numbers "
                         "from the other tools, then write them in, like 12.5 - 8.2"}
    if len(expression) > 200:
        return {"error": "expression is too long (the limit is 200 characters)"}
    try:
        value = _eval(ast.parse(expression.strip(), mode="eval").body)
    except ZeroDivisionError:
        return {"error": "division by zero"}
    except OverflowError:
        return {"error": "number too large"}
    except (SyntaxError, ValueError) as e:
        return {"error": f"cannot calculate that: {e}"}
    return {"result": round(value, 6) if isinstance(value, float) else value}


# ------------------------------------------- what the model sees, and the router
TOOL_FUNCS = {"search_filings": search_filings, "get_financials": get_financials, "stock_stats": stock_stats,
              "compare_stocks": compare_stocks, "calculator": calculator}

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "search_filings",
            "description": (
                "Search the TEXT of a company's SEC 10-K filings. Use this for facts in words, such as "
                "products, risks, competitors, segments or leadership. For numbers use get_financials."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "What to look for, in plain words"},
                    "ticker": {"type": "string", "description": "One of: " + ", ".join(TICKERS)},
                    "fiscal_year": {"type": "integer", "description": "The fiscal year the question asks about, e.g. 2025. Leave out if no year is mentioned."},
                },
                "required": ["query", "ticker"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_financials",
            "description": (
                "Get exact numbers from the 10-Ks: revenue, segment revenue, research_and_development, net_income, "
                "gross_profit, operating_income, margins, diluted_eps, operating_cash_flow, total_assets. Takes several "
                "companies and metrics at once, and already works out growth and which company grew more."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "companies": {"type": "string", "description": "One or more tickers, separated by commas"},
                    "metrics": {"type": "string", "description": "One or more metrics, separated by commas"},
                    "start_year": {"type": "integer", "description": "First fiscal year, only when comparing two years"},
                    "end_year": {"type": "integer", "description": "The fiscal year asked about"},
                },
                "required": ["companies", "metrics"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "stock_stats",
            "description": (
                "Get price statistics for ONE stock between two dates: first and last closing price, "
                "percent change, high, low and average volume. Use this for how a stock moved."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "ticker": {"type": "string", "description": "One of: " + ", ".join(TICKERS)},
                    "start": {"type": "string", "description": "Start date, YYYY-MM-DD"},
                    "end": {"type": "string", "description": "End date, YYYY-MM-DD"},
                },
                "required": ["ticker", "start", "end"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compare_stocks",
            "description": (
                "Compare how much TWO stocks moved over the same dates. Returns both percent changes, which "
                "one moved more, and the gap in points. Use this for any question about two stocks."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "ticker_a": {"type": "string", "description": "First ticker"},
                    "ticker_b": {"type": "string", "description": "Second ticker"},
                    "start": {"type": "string", "description": "Start date, YYYY-MM-DD. For a whole year use January 1."},
                    "end": {"type": "string", "description": "End date, YYYY-MM-DD. For a whole year use December 31."},
                },
                "required": ["ticker_a", "ticker_b", "start", "end"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculator",
            "description": (
                "Do arithmetic exactly. ALWAYS use this for percentages, growth rates and differences "
                "instead of calculating in your head. Only put in real numbers that other tools already "
                "gave you. Never use letters like x and y, or tool names."
            ),
            "parameters": {
                "type": "object",
                "properties": {"expression": {"type": "string", "description": "Numbers from earlier tool results, joined with + - * / ( )"}},
                "required": ["expression"],
            },
        },
    },
]


def run_tool(name, arguments):
    """Run one tool call from the model. Always returns a dict, never raises."""
    fn = TOOL_FUNCS.get(name)
    if fn is None:
        return {"error": f"unknown tool {name!r}. Available tools: {', '.join(TOOL_FUNCS)}"}
    if not isinstance(arguments, dict):
        return {"error": "arguments must be an object of named values"}
    try:
        return fn(**arguments)
    except TypeError:  # wrong or missing argument names
        return {"error": f"bad arguments for {name}. It takes: {', '.join(inspect.signature(fn).parameters)}"}
    except Exception as e:  # noqa: BLE001  (e.g. database is down)
        return {"error": f"{name} failed: {type(e).__name__}: {e}"}
