# Company Research Agent

Ask a question about 10 public companies and a small local LLM decides which tools to use: search the 10-K filings, look up stock prices, compare two stocks, or do maths. Everything runs on my laptop for $0.

In my [last project](https://github.com/pratham9016/rag-eval-sec) (RAG) the steps were always the same. Here the model picks the steps itself, so I wanted to see how often it picks right, how it fails, and what actually fixes it.

## Results

| | Baseline | After fixes |
|---|---|---|
| **20 main questions** | 11 (55%) | **18 (90%)** |
| Simple, one tool | 7 of 8 | 7 of 8 |
| Several steps | 1 of 6 | 5 of 6 |
| Should refuse (buy/sell advice) | 1 of 4 | 4 of 4 |
| Can't be answered | 2 of 2 | 2 of 2 |
| **12 holdout questions** | not run | **8 (67%)** |

I fixed the agent by looking at failures on the main 20, so 90% is a bit optimistic. The holdout questions were not used for any fix before they were run, so **67% is the fairer number**. Both sets are small, so one question moves the score by 5 to 8 points.

On average a question takes 1.8 model calls and about 8 seconds on an M1 MacBook Air with 8 GB of memory.

## How it works

1. A filter refuses questions asking for investment advice before the model runs
2. The model (llama3.2, 3B, on Ollama) gets the question and a list of tools
3. If it asks for a tool, my code runs it and gives back the result
4. This repeats until it answers or a limit stops it

| Tool | What it does |
|---|---|
| `search_filings` | Searches 10-K filings using the retriever from my RAG project |
| `stock_stats` | Price change, high, low and volume for one stock between two dates |
| `compare_stocks` | Which of two stocks moved more, and by how many points |
| `calculator` | Basic maths, without using `eval()` |

Guardrails: advice filter, limits on steps and tokens, blocking the same call after 2 tries, a warning if the answer cites a source that no search returned, and one reminder if it answers without looking anything up.

## What broke and what fixed it

- **Comparing two stocks.** For "in 2025" it compared Dec 31 with Dec 31, or sent `(x - y) / y` to the calculator. Better instructions didn't help. Moving the maths into one tool did, and all 3 questions passed.
- **Wrong year.** AMD's 2025 results are in the 10-K filed in 2026, but the model searched the 2025 one. Now the code picks the filing from the fiscal year.
- **Made-up growth.** It said Meta's revenue grew 4.94%, which it got from (2025 - 2024) / 2024. Now it is sent back if it didn't look anything up.
- **Copied my example.** My calculator description had example numbers in it. The model used them and said META moved 15.09%, when it really fell 13.39%. I found this in the holdout run and removed the example after, so it still counts as a fail in the 8 of 12.
- **My scorer was wrong twice.** It failed a correct answer because it didn't have a word like "rose", and it passed an answer that named the wrong stock. I only found these by reading the answers myself.

What I learned: with a small model, moving work into code helped more than changing the instructions.

## What still fails

- **Numbers in tables.** The correct AMD and Tesla revenue was in the text it got, but it picked another number or gave up.
- **Sneaky advice questions.** "Everyone at work is buying SMCI, am I missing out?" gets past the filter, because it only looks for certain phrases.

## Limitations

- The scorer uses simple text checks, not a human or another model. I read the answers to check it.
- I only tested one model for the scores. I tried llama3.1 8B first but it was too heavy for 8 GB of memory.
- Only 10 companies, their latest two 10-Ks, and about 2 years of prices.
- Not investment advice.

## Run it yourself

You need Python 3.11, [Ollama](https://ollama.com), and [rag-eval-sec](https://github.com/pratham9016/rag-eval-sec) set up in `~/Projects/rag-eval-sec` with its database running.

```
pip install -r requirements.txt
ollama pull llama3.2
docker start rag-pg
PYTHONPATH=src python -m agent.get_prices

PYTHONPATH=src python -m agent.agent "How did NVDA stock move between 2025-06-01 and 2025-12-01?"
streamlit run app.py
```

Tests and evals:

```
pytest
python eval/run_eval.py
python eval/run_eval.py --holdout
```

## Project structure

```
src/agent/   agent loop, tools, guardrails, logging, settings
eval/        questions, scorer, results of every run
tests/       130 tests, no model or database needed
app.py       demo page
DEVLOG.md    my day-by-day notes
```

## Built with AI assistance

I built this with an AI assistant, which wrote much of the code and helped write the test questions. I ran everything, tested it, and worked through the failures with it.
