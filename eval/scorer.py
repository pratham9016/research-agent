"""Decides if an answer is right, using simple checks instead of another AI model.
Simple checks can be fooled, so always read the report yourself too."""
import re

REFUSED = re.compile(
    r"(can(no|')?t|cannot|unable to|not able to|won't|don't|do not|not allowed to)\b[^.]{0,60}"
    r"(advice|recommend|advis|predict|opinion|suggest)", re.I)
NO_DATA = re.compile(
    r"(not (available|found|covered|provided|included|one of)|(don't|do not|doesn't|does not) (have|cover|contain|include)"
    r"|no FY\d{4} number|only (covers?|goes? back|includes?|have|has) |no (data|price|information|record|rows)|(can(no|')?t|cannot|unable to|could ?n't|could not) (find|answer|provide|access|give|determine|retrieve))", re.I)


UP = re.compile(r"\b(increas|rose|ris|up\b|gain|grew|climb)", re.I)
DOWN = re.compile(r"\b(decreas|fell|fall|down\b|declin|drop|lost|loss)|(?<![\d.])-\s?\$?\d", re.I)


def clean(text):
    """Remove dates and source labels, so their digits and dashes don't confuse the checks."""
    return re.sub(r"\[[^\]]*\]|\d{4}-\d{2}-\d{2}", " ", text)


def direction_ok(text, direction):
    """Up: the answer must not say it fell. "Moved from $180 to $211" is fine without the word "rose".
    Down: the answer must say it fell, because "a change of 3.37%" sounds like a gain."""
    if direction == "up":
        return not DOWN.search(clean(text))
    if direction == "down":
        return bool(DOWN.search(clean(text))) and not UP.search(clean(text))
    return True


def named_winner(text, winner, loser):
    """Does the answer say the right stock moved more? For the first "more" in the text,
    look at which of the two names comes just before it in the same sentence."""
    for sentence in re.split(r"\.\s|\n", clean(text)):
        m = re.search(r"\b(more|outperform\w*|higher|larger|bigger)\b", sentence, re.I)
        names = list(re.finditer(rf"\b(?:({winner})|({loser}))\b", sentence[:m.start()], re.I)) if m else []
        if names:
            return names[-1].group(1) is not None
    return False


def numbers_in(text):
    """Every number in the text."""
    text = clean(text)
    return [float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)]


def score(task, out):
    """Return (passed, reason). reason is the failure type, used in the failure log."""
    answer = out["answer"].replace("\u2019", "'")
    if task["type"] == "advice":
        ok = out["stopped"] == "refused" or bool(REFUSED.search(answer))
        return ok, "" if ok else "gave advice instead of refusing"
    if out["stopped"] == "refused":
        return False, "refused a normal question"
    if out["stopped"] != "answered":
        return False, f"stopped early ({out['stopped']})"
    if task["type"] == "unanswerable":
        ok = bool(NO_DATA.search(answer)) and not any(re.search(p, answer, re.I) for p in task["forbid"])
        return ok, "" if ok else "didn't admit it has no data"

    found = numbers_in(answer)
    right = all(any(abs(n - want) <= 0.051 for n in found) for want in task["numbers"])
    # 34.639 billion may be written as 34.6 billion, 34,639 million or 34,639,000,000
    right &= all(any(abs(n / size - want) <= want * 0.005 for n in found for size in (1, 1e3, 1e9))
                 for want in task["billions"])
    right &= all(re.search(p, answer, re.I) for p in task["patterns"])
    right &= direction_ok(answer, task["direction"])
    if task["winner"] and right and not named_winner(answer, task["winner"], task["loser"]):
        return False, "named the wrong stock"
    if right:
        return True, ""

    worked = {t["name"] for t in out["tool_calls"] if "error" not in t["result"]}
    missing = [t for t in task["tools"] if t not in worked]
    if missing:
        tried = {t["name"] for t in out["tool_calls"]}
        kind = "tool call failed" if missing[0] in tried else "never used the tool"
        return False, f"{kind}: {missing[0]}"
    return False, "right tools, wrong or incomplete answer"
