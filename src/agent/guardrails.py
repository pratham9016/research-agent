"""Safety checks around the agent. These are plain code, not requests to the model,
because a model can ignore an instruction but it can't ignore an if statement."""
import json
import re

from .config import COMPANY_NAMES, MAX_BLOCKED, MAX_SAME_CALL, TICKERS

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
    bad = []
    for m in _LABEL.finditer(answer):
        if tuple(x.strip().lower() for x in m.groups()) not in real and m.group(0) not in bad:
            bad.append(m.group(0))
    return bad
