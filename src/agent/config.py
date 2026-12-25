"""Settings in one place, so nothing is hard-coded inside the tools."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# The RAG project from Project 5. The search tool imports its retriever from here.
RAG_SRC = Path.home() / "Projects" / "rag-eval-sec" / "src" / "rag"

# Daily prices (date,ticker,open,close,volume). Made by: PYTHONPATH=src python -m agent.get_prices
PRICES_CSV = ROOT / "data" / "prices.csv"

TICKERS = ["NVDA", "AAPL", "MSFT", "GOOGL", "META", "TSLA", "AMD", "SMCI", "HOOD", "PLTR"]
