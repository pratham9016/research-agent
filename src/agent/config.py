"""Settings in one place, so nothing is hard-coded inside the tools."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# The RAG project from Project 5. The search tool imports its retriever from here.
RAG_SRC = Path.home() / "Projects" / "rag-eval-sec" / "src" / "rag"

# Daily prices (date,ticker,open,close,volume). Made by: PYTHONPATH=src python -m agent.get_prices
PRICES_CSV = ROOT / "data" / "prices.csv"

COMPANY_NAMES = ["nvidia", "apple", "microsoft", "google", "alphabet", "meta", "tesla", "amd",
                 "super micro", "supermicro", "robinhood", "palantir"]
TICKERS = ["NVDA", "AAPL", "MSFT", "GOOGL", "META", "TSLA", "AMD", "SMCI", "HOOD", "PLTR"]

# Which 10-K holds a fiscal year's results? These companies end their year in December and file
# early the next year, so fiscal 2025 is in the 10-K filed in 2026. The other four (NVDA, AAPL,
# MSFT, SMCI) file in the same calendar year their fiscal year is named after.
FILED_NEXT_YEAR = {"GOOGL", "META", "TSLA", "AMD", "HOOD", "PLTR"}
FILING_YEARS = (2025, 2026)  # first and last filing year in the database

# The model
OLLAMA_URL = "http://localhost:11434/api/chat"
MODEL = "llama3.2"  # small (2 GB). "llama3.1:8b" (4.9 GB) is smarter but made my Mac very slow.
KEEP_ALIVE = "1m"   # Ollama frees the model's memory 1 minute after the last call
NUM_CTX = 4096  # how much text the model can see at once. 8192 made my Mac very slow.
PASSAGES = 4    # filing passages per search, so the text fits inside NUM_CTX

# Guardrail limits, per question
MAX_STEPS = 8          # model calls
MAX_TOKENS = 40_000    # total tokens read + written
MAX_SAME_CALL = 2      # times the exact same tool call may run (2, so a failed call can be retried once)
MAX_BLOCKED = 2        # blocked repeats before we give up

# Every run is saved here, one JSON object per line
LOG_FILE = ROOT / "logs" / "runs.jsonl"
