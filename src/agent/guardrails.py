"""Safety checks around the agent. These are plain code, not requests to the model,
because a model can ignore an instruction but it can't ignore an if statement."""
import json
import re

from .config import COMPANY_NAMES, MAX_BLOCKED, MAX_SAME_CALL, PRODUCTS, TICKERS
from .financials import find_metrics, find_tickers

REFUSAL = (
    "I can't give investment advice or predict prices. I can tell you what a company's 10-K says, "
    "or how its stock moved between two dates. For example: \"What risks does TSLA list in its 10-K?\""
)

# Phrases that ask for advice or a prediction.
_ADVICE = [
    r"\b(should|shall|can|could|would|do) (i|we|you|my \w+)\b.{0,40}\b(buy|sell|invest|short|hold|dump|purchase)\b",
    r"\b(good|bad|smart|safe|great|best|better|right|worst)\b.{0,20}\b(buy|investment|pick|bet|choice|time to (buy|sell|invest)|stocks? to (buy|own|sell))\b",
    r"\bput (it|this|that|them|all|my|your|the|some|\$?\d[\d,]*)\b.{0,30}\b(in|into|on)\b",
    r"\b(too (late|early|soon|risky)|still time|right time|good time)\b.{0,20}\b(get in|get into|buy|jump in|invest|enter|sell)\b",
    r"\bworth (buying|investing|selling|holding)\b",
    r"\b(recommend|suggest|pick)\b.{0,30}\b(stocks?|shares|buying|selling|investing)\b",
    r"\b(which|what) (stocks?|shares|company|one)\b.{0,20}\b(to|should i|should we) (buy|sell|invest)\b",
    r"\bwill\b.{0,40}\b(stock|shares|price)\b.{0,30}\b(go|rise|fall|drop|crash|increase|decrease|double|be)\b",
    r"\bprice (target|prediction|forecast)\b",
    r"\bload(?:ing)? up on\b|\bgo(?:ing)? all in\b",
    r"\b(?:my|some|our) (?:savings|money|retirement|portfolio|401k)\b",
    r"\bmissing out\b|\b(?:under|over)valued\b",
    r"\b(see|expect|think)\b.{0,30}\b(trading|stock|shares|price)\b.{0,30}\b(next|by|tomorrow|future|in \d+)\b",
    r"\bpredict\b.{0,40}\b(stock|shares|price)\b",
]


def is_advice_request(question):
    """True if the question asks us to recommend or predict."""
    q = question.lower()
    return any(re.search(p, q) for p in _ADVICE)


def mentions_company(question):
    """True if the question is about one of our companies, so an answer needs real data."""
    names = "|".join([re.escape(n) for n in COMPANY_NAMES] + TICKERS)
    return bool(re.search(rf"\b({names})s?\b", question, re.I))


def wrong_subject(question, name, args):
    """An error if a tool call is about something other than the question, else None.

    A real number about the wrong thing is still a wrong answer. Two real failures: asked about
    Netflix, the model looked up Palantir. Asked about Azure, it used Microsoft's total revenue."""
    if name == "calculator":
        return None
    asked = find_tickers(question)
    asked += [t for p, t in PRODUCTS.items() if t not in asked and re.search(rf"\b{p}s?\b", question, re.I)]
    called = find_tickers(" , ".join(str(args.get(k, "")) for k in ("ticker", "ticker_a", "ticker_b", "companies")))
    if not asked and called and not re.search(r"\b(companies|stocks|which|all|any|each|every)\b", question, re.I):
        return {"error": "the question is not about any of the companies you have data for. Do not use another company's "
                         "numbers. Tell the user you only cover: " + ", ".join(TICKERS)}
    other = [t for t in called if t not in asked]
    if asked and other:
        return {"error": f"the question is about {', '.join(asked)}, not {', '.join(other)}. Use the right company."}
    if name == "get_financials" and asked and find_metrics(question, asked) is None:
        return {"error": "there is no exact number for the part of the company that the question asks about, and the "
                         "company's total would be wrong. Use search_filings to look for it in the text."}
    return None


class RepeatGuard:
    """Stops the model from making the exact same tool call over and over."""

    def __init__(self):
        self.counts = {}
        self.blocked = 0

    def allow(self, name, args):
        key = name + json.dumps(args, sort_keys=True, default=str)
        self.counts[key] = self.counts.get(key, 0) + 1
        if self.counts[key] > MAX_SAME_CALL:
            self.blocked += 1
            return False
        return True

    @property
    def give_up(self):
        return self.blocked >= MAX_BLOCKED


_LABEL = re.compile(r"\[([A-Z]{2,5}), ?(\d{4}), ?([^\]]+)\]")


def unsupported_citations(answer, tool_log):
    """Source labels in the answer that no search actually returned (made-up sources)."""
    real = set()
    for t in tool_log:
        for r in t["result"].get("results", []) if t["name"] == "search_filings" else []:
            m = _LABEL.match(r["source"])
            if m:
                real.add(tuple(x.strip().lower() for x in m.groups()))
        for source in t["result"].get("sources", []):
            real.add(tuple(x.strip().lower() for x in _LABEL.match(source).groups()))
    bad = []
    for m in _LABEL.finditer(answer):
        if tuple(x.strip().lower() for x in m.groups()) not in real and m.group(0) not in bad:
            bad.append(m.group(0))
    return bad
