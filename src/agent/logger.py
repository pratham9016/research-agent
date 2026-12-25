"""Saves every run to logs/runs.jsonl, so we can see later what the agent did and why.

One run = one line of JSON. That makes it easy to add to and easy to read back.
See the last runs:  PYTHONPATH=src python -m agent.logger
"""
import json
import sys
from datetime import datetime

from . import config

MAX_RESULT = 500  # characters of each tool result we keep


def log_run(question, out, seconds):
    """Add one finished run to the log file and return what was saved."""
    entry = {
        "time": datetime.now().isoformat(timespec="seconds"),
        "model": config.MODEL,
        "question": question,
        "answer": out["answer"],
        "stopped": out["stopped"],
        "written_by": out.get("written_by", "model"),
        "steps": out["steps"],
        "tokens": out["tokens"],
        "seconds": round(seconds, 1),
        "tool_calls": [
            {
                "name": t["name"],
                "arguments": t["arguments"],
                "ok": "error" not in t["result"],
                "seconds": t["seconds"],
                "result": json.dumps(t["result"])[:MAX_RESULT],
            }
            for t in out["tool_calls"]
        ],
    }
    config.LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with config.LOG_FILE.open("a") as f:
        f.write(json.dumps(entry) + "\n")
    return entry


def read_runs():
    """All saved runs, oldest first."""
    if not config.LOG_FILE.exists():
        return []
    return [json.loads(line) for line in config.LOG_FILE.read_text().splitlines() if line.strip()]


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    runs = read_runs()
    if not runs:
        print("No runs saved yet. Ask the agent something first.")
        return
    for r in runs[-n:]:
        failed = sum(not t["ok"] for t in r["tool_calls"])
        print(f"{r['time']}  {r['model']}  {r['seconds']}s  {r['tokens']} tokens  {r['stopped']}")
        print(f"  Q: {r['question']}")
        print(f"  tools: {', '.join(t['name'] for t in r['tool_calls']) or 'none'}" + (f"  ({failed} failed)" if failed else ""))
    print(f"\n{len(runs)} runs saved in total")


if __name__ == "__main__":
    main()
