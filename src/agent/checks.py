"""Checks the model's answer against what the tools really returned.

A small model can read the right data and still write the wrong number. So every number in
the answer must appear in a tool result (or in the question)."""
import json
import re

NUMBER = re.compile(r"(\$ ?)?(?<![\w.])(\d[\d,]*(?:\.\d+)?)\s?(%|percent|points?|billion|million|trillion|thousand|bn|[BMTK]\b)?", re.I)
MONTH = r"(?:Jan|Feb|Mar|Apr|May|June?|July?|Aug|Sept?|Oct|Nov|Dec)[a-z]*\.?"


def clean(text):
    """Remove things that hold digits but aren't facts to check: dates, labels, list numbers."""
    text = re.sub(r"\[[^\]]*\]|\d{4}-\d{2}-\d{2}|\b10-?[KQ]\b", " ", text, flags=re.I)
    text = re.sub(rf"\b{MONTH} \d{{1,2}}(?:st|nd|rd|th)?\b,?|\b\d{{1,2}} {MONTH}", " ", text)
    return re.sub(r"(?m)^\s*\d+[.)]\s", " ", text)


def all_numbers(text):
    return {float(n.replace(",", "")) for _, n, _ in NUMBER.findall(text) if n.strip(",")}


def same(shown, value):
    """Is `shown` (text like 12.9) a rounded way to write `value` (like 12.914)?"""
    decimals = len(shown.split(".")[1]) if "." in shown else 0
    return abs(float(shown.replace(",", "")) - abs(value)) <= 0.51 * 10 ** -decimals


def unverified_numbers(answer, question, tool_log):
    """Numbers in the answer that no tool returned."""
    texts = [question] + [json.dumps(t["result"], ensure_ascii=False) for t in tool_log if "error" not in t["result"]]
    known = set().union(*(all_numbers(t) for t in texts))
    bad = []
    for m in NUMBER.finditer(clean(answer)):
        dollar, n, unit = m.group(1), m.group(2).rstrip(","), (m.group(3) or "").lower()
        value = float(n.replace(",", ""))
        plain = not dollar and not unit and "." not in n
        if plain and (value <= 12 or 1990 <= value <= 2035):
            continue  # "two segments", "in 2025"
        scales = [1]
        if dollar or unit in ("billion", "million", "trillion", "thousand", "bn", "b", "m", "t", "k"):
            scales = [1, 1e-3, 1e-6, 1e-9, 1e3, 1e6]  # tables are in thousands or millions
        if not any(same(n, k * s) for k in known for s in scales):
            bad.append(m.group(0).strip())
    return list(dict.fromkeys(bad))


def missing_facts(answer, facts):
    """Facts the question asked for whose numbers are not in the answer.
    Each fact is about one company and one metric; its newest number or its % change must be there."""
    given = [n.rstrip(",") for _, n, _ in NUMBER.findall(clean(answer))]
    missing = []
    for fact in facts:
        if ": " not in fact or "FY" not in fact or " no FY" in fact:
            continue
        wanted = re.findall(r"FY\d{4} -?\$?([\d,.]*\d)", fact)[-1:] + re.findall(r"(?:up|down) ([\d.]+)(?:%| points)", fact)
        values = [float(w.replace(",", "")) for w in wanted]
        # "$34.64 billion" may be written as "$34,640 million"
        if not any(same(n, v * s) or abs(float(n.replace(",", "")) / (v * s or 1) - 1) < 0.001
                   for n in given for v in values for s in (1, 1000)):
            missing.append(fact)
    return missing


def wrong_winner(answer, winner, loser):
    """Does the answer say the wrong company moved or grew more? winner and loser are lists of names.
    It looks at the last name before the first word like "more" or "higher"."""
    names = "|".join(re.escape(n) for n in winner + loser)
    for sentence in re.split(r"\.\s|\n", clean(answer)):
        m = re.search(r"\b(more|higher|highest|bigger|biggest|larger|largest|greater|faster|outperform\w*)\b", sentence, re.I)
        before = re.findall(rf"\b({names})\b", sentence[:m.start()], re.I) if m else []
        if before:
            return before[-1].lower() in [n.lower() for n in loser]
    return False


def unverified_names(answer, question, tool_log):
    """For "who" questions: names of people in the answer that are in no tool result."""
    if not re.search(r"\b(who|founders?|founded|ceo|cfo|chief|chairman|directors?|executives?)\b", question, re.I):
        return []
    known = " ".join([question] + [json.dumps(t["result"], ensure_ascii=False) for t in tool_log]).lower()
    names = re.findall(r"\b[A-Z][a-z]+(?: [A-Z]\.)? [A-Z][a-z]+\b", clean(answer))
    # look for the last name, because "Alex Karp" may be "Alexander Karp" in the filing
    return list(dict.fromkeys(n for n in names if n.split()[-1].lower() not in known))
