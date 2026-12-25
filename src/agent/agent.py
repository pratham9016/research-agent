"""The agent loop.

The idea in one paragraph: we send the model the question plus the list of tools.
The model either answers, or asks for a tool ("call stock_stats with these arguments").
If it asks, WE run the tool, add the result to the conversation, and ask the model again.
We repeat until it answers, or until a guardrail stops it (see guardrails.py).

Run it:  PYTHONPATH=src python -m agent.agent "your question"
"""
import json
import sys
import time
from datetime import date

import requests

from .config import KEEP_ALIVE, MAX_STEPS, MAX_TOKENS, MODEL, NUM_CTX, OLLAMA_URL
from .guardrails import REFUSAL, RepeatGuard, is_advice_request, mentions_company, unsupported_citations
from .logger import log_run
from .tools import TOOL_FUNCS, TOOL_SCHEMAS, run_tool

SYSTEM_PROMPT = """You are a research assistant for 10 companies: NVDA, AAPL, MSFT, GOOGL, META, TSLA, AMD, SMCI, HOOD, PLTR.
You have four tools:
- search_filings: facts from the companies' SEC 10-K filings.
- stock_stats: price statistics for one stock between two dates.
- compare_stocks: which of two stocks moved more, and by how many points.
- calculator: exact arithmetic.

Rules:
- Get facts from the tools. Never guess numbers.
- Do ALL arithmetic (percentages, growth, differences) with the calculator.
- If a tool returns an error, read it and try again with corrected arguments.
- If the tools do not have the answer, say so plainly.
- Never give investment advice or predict prices.
- After each filing fact, write the source label exactly as the search returned it, like [NVDA, 2026, Business].
- Keep the answer short: 5 sentences or fewer. Say each thing once.
Today's date is {today}."""


class OllamaError(Exception):
    """A problem with Ollama, with a message that says how to fix it."""


def chat(messages, model=MODEL):
    """Send the conversation to Ollama and return the model's reply message."""
    try:
        r = requests.post(
            OLLAMA_URL,
            json={"model": model, "messages": messages, "tools": TOOL_SCHEMAS, "stream": False,
                  "keep_alive": KEEP_ALIVE,
                  "options": {"temperature": 0, "num_ctx": NUM_CTX}},
            timeout=300,
        )
    except requests.exceptions.Timeout:
        raise OllamaError("Ollama took longer than 5 minutes. Close some apps and try again.") from None
    except requests.exceptions.ConnectionError:
        raise OllamaError("Ollama isn't running. Open the Ollama app and try again.") from None
    if r.status_code == 404:
        raise OllamaError(f"The model {model} isn't downloaded. Run: ollama pull {model}")
    if not r.ok:
        raise OllamaError(f"Ollama returned an error ({r.status_code}): {r.text[:200]}")
    data = r.json()
    message = data["message"]
    message["tokens"] = data.get("prompt_eval_count", 0) + data.get("eval_count", 0)
    return message


def _arguments(call):
    """Ollama usually gives arguments as a dict, but handle a JSON string too."""
    args = call["function"].get("arguments", {})
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            return None
    return args


def _calls_written_as_text(content):
    """Small models sometimes WRITE a tool call in their answer, like
    {"name": "search_filings", "parameters": {...}}, instead of really making it.
    Find those and turn them into proper tool calls."""
    calls, pos = [], 0
    decoder = json.JSONDecoder()
    while (pos := content.find("{", pos)) != -1:
        try:
            obj, end = decoder.raw_decode(content, pos)
        except json.JSONDecodeError:
            pos += 1
            continue
        pos = end
        args = obj.get("parameters", obj.get("arguments"))
        if obj.get("name") in list(TOOL_FUNCS) and isinstance(args, dict):
            calls.append({"function": {"name": obj["name"], "arguments": args}})
    return calls


def _looks_like_broken_call(content):
    """True if the answer is really a tool call with broken JSON, not an answer for the user."""
    return any(f'"name": "{name}"' in content or f'"name":"{name}"' in content for name in TOOL_FUNCS)


def run_agent(question, chat_fn=chat, max_steps=MAX_STEPS, max_tokens=MAX_TOKENS):
    """Answer one question. Returns a dict with the answer and what happened on the way.

    chat_fn is a parameter so tests can plug in a pretend model."""
    if is_advice_request(question):  # refuse before the model is even called
        return {"answer": REFUSAL, "steps": 0, "tokens": 0, "tool_calls": [], "stopped": "refused", "messages": []}

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT.format(today=date.today().isoformat())},
        {"role": "user", "content": question},
    ]
    tool_log = []  # every tool call: name, arguments, result
    guard = RepeatGuard()
    tokens = 0
    reminded = False

    def finish(answer, stopped):
        return {"answer": answer, "steps": step, "tokens": tokens, "tool_calls": tool_log,
                "stopped": stopped, "messages": messages}

    for step in range(1, max_steps + 1):
        reply = dict(chat_fn(messages))
        tokens += reply.pop("tokens", 0)
        calls = reply.get("tool_calls") or []
        if not calls:
            calls = _calls_written_as_text(reply.get("content") or "")
            if calls:  # store it as a real tool call, so the conversation makes sense
                reply = {"role": "assistant", "content": "", "tool_calls": calls}
        messages.append(reply)

        if not calls:  # no tool asked for, so this is the final answer
            answer = reply.get("content") or ""
            if _looks_like_broken_call(answer):
                messages.append({"role": "user", "content": "That tool call was broken, so it did not run. Call one "
                                 "tool at a time, with plain values. Never put one tool inside another."})
                continue
            looked_up = any(t["name"] != "calculator" for t in tool_log)
            if not looked_up and not reminded and mentions_company(question):
                reminded = True  # only once, so it can still say "I don't know"
                messages.append({"role": "user", "content": "You answered without looking anything up. Use "
                                 "search_filings, stock_stats or compare_stocks first, then answer the question."})
                continue
            fake = unsupported_citations(answer, tool_log)
            if fake:
                answer += f"\n\nWARNING: no search returned these sources, so don't trust them: {', '.join(fake)}"
            return finish(answer, "answered")

        for call in calls:
            name = call["function"]["name"]
            args = _arguments(call)
            started = time.perf_counter()
            if args is None:
                result = {"error": "arguments were not valid JSON"}
            elif not guard.allow(name, args):
                result = {"error": "you already made this exact call. Use the earlier result, or try something different."}
            else:
                result = run_tool(name, args)
            tool_log.append({"name": name, "arguments": args, "result": result,
                             "seconds": round(time.perf_counter() - started, 1)})
            messages.append({"role": "tool", "tool_name": name, "content": json.dumps(result)})

        if guard.give_up:
            return finish("I kept repeating the same step, so I stopped. I don't have a reliable answer.", "repeated_calls")
        if tokens >= max_tokens:
            return finish("I hit the token limit before finishing, so I can't give a reliable answer.", "max_tokens")

    return finish("I ran out of steps before finishing, so I can't give a reliable answer.", "max_steps")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit('Usage: PYTHONPATH=src python -m agent.agent "your question"')
    question = " ".join(sys.argv[1:])
    start = time.perf_counter()
    try:
        out = run_agent(question)
    except OllamaError as e:
        sys.exit(f"\n{e}")
    seconds = time.perf_counter() - start
    log_run(question, out, seconds)
    for t in out["tool_calls"]:
        print(f"  tool: {t['name']}({t['arguments']})")
        if "error" in t["result"]:
            print(f"    -> ERROR: {t['result']['error']}")
    print(f"\n{out['answer']}\n\n({out['steps']} model calls, {out['tokens']} tokens, {seconds:.0f}s, stopped: {out['stopped']})")
