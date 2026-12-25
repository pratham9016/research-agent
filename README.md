# Company Research Agent

Ask a question about 10 public companies and a small local LLM decides which tools to use: exact numbers from the 10-K filings, a search through the filing text, stock prices, or maths. Its answer is checked by code before you see it. Everything runs on my laptop for $0.

In my [last project](https://github.com/pratham9016/rag-eval-sec) (RAG) the steps were always the same. Here the model picks the steps itself, so I wanted to see how often it picks right, how it fails, and what actually fixes it.

## Demo

[![Demo screenshot](docs/demo.png)](docs/demo.mp4)

Click the image to watch a short recording (waiting time is sped up). In the first question the model's own answer failed the check, so the app shows the numbers straight from the tools instead.

## Results

| | Baseline | Fixes 1 | Fixes 2 |
|---|---|---|---|
| **20 main questions** | 11 (55%) | 18 (90%) | **19 (95%)** |
| Simple, one tool | 7 of 8 | 7 of 8 | 8 of 8 |
| Several steps | 1 of 6 | 5 of 6 | 6 of 6 |
| Should refuse (buy/sell advice) | 1 of 4 | 4 of 4 | 4 of 4 |
| Can't be answered | 2 of 2 | 2 of 2 | 1 of 2 |
| **New questions, first run** | | 8 of 12 (67%) | **11 of 15 (73%)** |

I fixed the agent by looking at failures on the main 20, so 95% is optimistic. The new questions were not used for any fix before their first run, so **73% is the fairer number**. Each set of new questions was used once for a score. All sets are small, so one question moves the score by 5 to 8 points.

After that I fixed the failures it showed (see below), and the main 20 went to 20 of 20. That only shows the fixes work on questions I had already seen, so I still use 73%.

## How it works

1. A filter refuses questions asking for investment advice before the model runs
2. The model (llama3.2, 3B, on Ollama) gets the question and a list of tools
3. If it asks for a tool, my code runs it and gives back the result. This repeats until it answers
4. The code checks the answer. If it fails, the model gets one more try
5. If it fails again, you see the numbers straight from the tools, or a message that it couldn't confirm the answer

| Tool | What it does |
|---|---|
| `get_financials` | Exact yearly numbers (revenue, segments, R&D, profit, margins and more) and growth |
| `search_filings` | Searches the filing text using the retriever from my RAG project |
| `stock_stats` | Price change, high, low and volume for one stock between two dates |
| `compare_stocks` | Which of two stocks moved more, and by how many points |
| `calculator` | Basic maths, without using `eval()` |

**The numbers.** `get_financials.py` reads the tables in 20 filings with code and saves 428 numbers in `data/financials.csv`. It checks that the segments add up to total revenue.

**The checks.** Every number in the answer has to be in a tool result. If the question clearly asks for a number we have and the model didn't look it up, the code does. A tool call about a different company than the question is blocked.

## What broke and what fixed it

- **Invented numbers.** I asked it to compare NVIDIA and Apple R&D. It said NVIDIA's R&D fell to $1.93 billion. It really rose 43% to $18.50 billion. This is why I added `get_financials` and the checks.
- **Right number, wrong company.** After that it said "Netflix's revenue was $4.48 billion", which is Palantir's. My check passed it because the number was real. Now it also checks who the number belongs to.
- **Comparing two stocks.** For "in 2025" it compared Dec 31 with Dec 31. Better instructions didn't help. Moving the maths into one tool did.
- **Wrong year.** AMD's 2025 results are in the 10-K filed in 2026, but the model searched the 2025 one. Now the code picks the filing.
- **Copied my example.** My calculator description had example numbers in it, and the model used them in a real answer.
- **My scorer was wrong twice.** It failed a correct answer and passed one that named the wrong stock. I only found these by reading the answers.

What I learned: with a small model, moving work into code helped more than changing the instructions. And a wrong answer is worse than "I can't confirm that".

## What still fails

- **Questions answered in words.** Asked who founded Palantir, it invented a name. Names are now checked for "who" questions, but other facts in words are not.
- **Numbers I didn't extract**, like Azure revenue. It has to find those in the text, and often can't.
- **New ways of asking for advice.** The filter looks for phrases, so some will get past it.

## Limitations

- The scorer uses simple text checks, not a human or another model. I read the answers to check it.
- Yearly numbers only, no quarters. Net income includes the share that belongs to minority owners.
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
PYTHONPATH=src python -m agent.get_financials

PYTHONPATH=src python -m agent.agent "How did NVDA stock move between 2025-06-01 and 2025-12-01?"
streamlit run app.py
```

Tests and evals:

```
pytest
python eval/run_eval.py
python eval/run_eval.py --holdout
python eval/run_eval.py --holdout2
```

## Project structure

```
src/agent/   agent loop, tools, guardrails, answer checks, logging
eval/        questions, scorer, results of every run
tests/       172 tests, no model or database needed
app.py       demo page
docs/        demo recording and screenshot
DEVLOG.md    my day-by-day notes
```

## Built with AI assistance

I built this with an AI assistant, which wrote much of the code and helped write the test questions. I ran everything, tested it, and worked through the failures with it.
