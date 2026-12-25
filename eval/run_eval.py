"""Runs the agent on every task in tasks.jsonl and writes a report.

All tasks:   python eval/run_eval.py
Some tasks:  python eval/run_eval.py t01 t05
Holdouts:    python eval/run_eval.py --holdout    (12 questions, new at the time of the first fixes)
             python eval/run_eval.py --holdout2   (15 questions, written after get_financials was added)
"""
import json
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))

from agent import config  # noqa: E402
from agent.agent import OllamaError, run_agent  # noqa: E402
from scorer import score  # noqa: E402


def report(rows):
    """Build the report as markdown text."""
    n = len(rows)
    passed = sum(r["passed"] for r in rows)
    lines = [f"# Eval report: {config.MODEL}", "", f"**{passed} of {n} passed ({passed / n:.0%})**", "",
             "| Type | Passed |", "|---|---|"]
    for kind in dict.fromkeys(r["type"] for r in rows):
        group = [r["passed"] for r in rows if r["type"] == kind]
        lines.append(f"| {kind} | {sum(group)} of {len(group)} |")
    lines += ["", f"Average per task: {sum(r['steps'] for r in rows) / n:.1f} model calls, "
                  f"{sum(r['tokens'] for r in rows) / n:.0f} tokens, {sum(r['seconds'] for r in rows) / n:.0f} seconds"]
    by_code = sum(r["written_by"] == "code" and r["stopped"] == "answered" for r in rows)
    lines += ["", f"Answers written by code because the model's own answer failed the checks: {by_code}"]
    failures = Counter(r["reason"] for r in rows if not r["passed"])
    if failures:
        lines += ["", "## Why it failed", "", "| Reason | Times |", "|---|---|"]
        lines += [f"| {reason} | {count} |" for reason, count in failures.most_common()]
    lines += ["", "## Every task"]
    for r in rows:
        lines += ["", f"### {r['id']} {'PASS' if r['passed'] else 'FAIL: ' + r['reason']}", "",
                  f"- Question: {r['question']}", f"- Correct answer: {r['gold']}", "- Tools:"]
        lines += [f"  - {t['name']}({json.dumps(t['arguments'])})" + (f" -> ERROR: {t['result']['error']}" if "error" in t["result"] else "")
                  for t in r["tool_calls"]] or ["  - none"]
        lines += ["- Agent's answer:", "", "> " + r["answer"].replace("\n", "\n> ")]
    return "\n".join(lines) + "\n"


def main():
    args = sys.argv[1:]
    name = next((a.removeprefix("--") for a in args if a.startswith("--holdout")), "tasks")
    args = [a for a in args if not a.startswith("--")]
    tasks = [json.loads(line) for line in (HERE / f"{name}.jsonl").read_text().splitlines() if line.strip()]
    if args:
        tasks = [t for t in tasks if t["id"] in args]
    if not tasks:
        sys.exit("No tasks with those ids.")
    rows = []
    for i, task in enumerate(tasks, 1):
        print(f"[{i}/{len(tasks)}] {task['id']} {task['question']}", flush=True)
        start = time.perf_counter()
        try:
            out = run_agent(task["question"])
        except OllamaError as e:
            print(f"\nStopped: {e}")
            break
        passed, reason = score(task, out)
        seconds = round(time.perf_counter() - start, 1)
        rows.append({**{k: task[k] for k in ("id", "type", "question", "gold")}, "passed": passed, "reason": reason,
                     "seconds": seconds, **{k: out[k] for k in ("answer", "stopped", "written_by", "steps", "tokens", "tool_calls")}})
        print(f"    {'PASS' if passed else 'FAIL: ' + reason}  ({seconds}s)", flush=True)
    if not rows:
        return
    name = f"{'' if name == 'tasks' else name + '_'}{config.MODEL.replace(':', '-')}_{datetime.now():%Y-%m-%d_%H%M}.md"
    path = HERE / "results" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(report(rows))
    path.with_suffix(".json").write_text(json.dumps(rows, indent=1))  # full data, so answers can be re-scored later
    print(f"\n{sum(r['passed'] for r in rows)} of {len(rows)} passed. Report: eval/results/{name}")


if __name__ == "__main__":
    main()
