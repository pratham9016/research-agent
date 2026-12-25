"""Download 2 years of daily prices for our 10 tickers into data/prices.csv.
Run from the project root:  PYTHONPATH=src python -m agent.get_prices
Needs:  pip install yfinance  (and an internet connection)."""
import csv

import yfinance as yf

from .config import PRICES_CSV, TICKERS


def main():
    df = yf.download(TICKERS, period="2y", auto_adjust=False, group_by="ticker", progress=False)
    PRICES_CSV.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with PRICES_CSV.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "ticker", "open", "close", "volume"])
        for t in TICKERS:
            sub = df[t].dropna()
            for day, row in sub.iterrows():
                w.writerow([day.strftime("%Y-%m-%d"), t, round(row["Open"], 4), round(row["Close"], 4), int(row["Volume"])])
                n += 1
            print(f"{t}: {len(sub)} days")
    print(f"saved {n} rows to {PRICES_CSV}")


if __name__ == "__main__":
    main()
