"""Exact numbers from the 10-Ks: looks them up, compares years and companies, and works out
which numbers a question is asking for. No model is involved, so the numbers can't be made up."""
import csv
import re

from . import config

# metric -> (name to show, words people use for it)
METRICS = {
    "cost_of_revenue": ("cost of revenue", r"cost of (?:revenues?|sales|goods sold)"),
    "gross_margin": ("gross margin", r"gross margins?"),
    "operating_margin": ("operating margin", r"operating margins?"),
    "net_margin": ("net profit margin", r"(?:net |profit |net profit )margins?"),
    "gross_profit": ("gross profit", r"gross (?:profits?|income)"),
    "operating_income": ("operating income", r"operating (?:income|profits?|earnings)|income from operations"),
    "operating_cash_flow": ("operating cash flow", r"(?:operating )?cash flows?(?: from operations)?"),
    "diluted_eps": ("diluted earnings per share", r"(?:diluted )?(?:earnings per share|eps)\b"),
    "research_and_development": ("research and development spending",
                                 r"r ?(?:&|and|n) ?d\b(?: expenses?| spending| costs?)?"
                                 r"|research (?:and|&) development(?: expenses?| spending| costs?)?"
                                 r"|research (?:expenses?|spending|costs?)"),
    "net_income": ("net income", r"net (?:income|profits?|earnings)|profits?|earnings|bottom line"),
    "total_assets": ("total assets", r"(?:total )?assets"),
    "revenue": ("total revenue", r"(?:total |net )*(?:revenues?|sales)"),
}
# part of a company -> words people use for it
SEGMENTS = {
    "AAPL": {"iPhone": r"iphones?", "Mac": r"macs?", "iPad": r"ipads?", "Services": r"services",
             "Wearables, Home and Accessories": r"wearables(?:, home and accessories)?"},
    "MSFT": {"Intelligent Cloud": r"intelligent cloud", "More Personal Computing": r"(?:more )?personal computing",
             "Productivity and Business Processes": r"productivity(?: and business processes)?"},
    "GOOGL": {"Google Cloud": r"(?:google )?cloud", "Google Services": r"google services", "Other Bets": r"other bets"},
    "META": {"Family of Apps": r"family of apps|foa", "Reality Labs": r"reality labs"},
    "NVDA": {"Compute & Networking": r"compute (?:&|and) networking", "Graphics": r"graphics"},
    "AMD": {"Data Center": r"data cent(?:er|re)", "Client and Gaming": r"client (?:&|and) gaming", "Embedded": r"embedded"},
    "TSLA": {"automotive": r"automotive", "Energy generation and storage": r"energy(?: generation and storage)?",
             "Services and other": r"services(?: and other)?"},
    "HOOD": {"Transaction-based": r"transaction(?:-| )based", "Net interest": r"net interest"},
    "PLTR": {"Government": r"government", "Commercial": r"commercial"},
}
GROWTH = re.compile(r"\b(grow\w*|grew|growth|increas\w*|decreas\w*|chang\w*|ris\w*|rose|f[ae]ll|gain\w*|drop\w*|up|down)\b", re.I)
# "how much revenue" is about the total, but "Azure revenue" is about something we don't have
PLAIN_WORDS = set("a an the its their his her total net annual yearly full much many in of and or & vs versus for from "
                  "what's whats is was were are had has have with by highest higher more most lowest lower less fiscal year "
                  "company's companys compare between s fy did does do make made to on more".split())


def load():
    """{(ticker, year, metric): (value, filing year)}"""
    if not config.FINANCIALS_CSV.exists():
        return {}
    with config.FINANCIALS_CSV.open(newline="") as f:
        data = {(r["ticker"], int(r["fiscal_year"]), r["metric"]): (float(r["value"]), int(r["filed"]))
                for r in csv.DictReader(f)}
    for (t, y, m), (revenue, filed) in list(data.items()):
        if m == "revenue":
            for margin, part in (("gross_margin", "gross_profit"), ("operating_margin", "operating_income"), ("net_margin", "net_income")):
                if (t, y, part) in data:
                    data[(t, y, margin)] = (data[(t, y, part)][0] / revenue * 100, filed)
    return data


# ---------------------------------------------------------- reading a question
def find_tickers(text):
    """Our companies mentioned in a text, by ticker or by name, in order."""
    names = {**config.COMPANY_NAMES, **{t.lower(): t for t in config.TICKERS}}
    pattern = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    found = [names[m.group(1).lower()] for m in re.finditer(rf"\b({pattern})(?:s|'s)?\b", text, re.I)]
    return list(dict.fromkeys(found))


def find_metrics(text, tickers):
    """The metrics a text asks for. None if it asks for a number that we don't have."""
    text = re.sub(r"_", " ", text.replace("\u2019", "'"))
    found, rest = [], text
    for ticker in tickers:
        parts = SEGMENTS.get(ticker, {})
        any_part = "|".join(parts.values())
        for name, words in parts.items():
            # "iPhone revenue", or the first one in "government and commercial revenue"
            pattern = (rf"\b(?:{words})(?:(?:,| and|, and| or| vs\.?| versus| &) (?:{any_part}))*"
                       r"(?:'s)?(?: segment)?(?: revenues?| sales)\b")
            m = re.search(pattern, text, re.I)
            if m:
                found.append(f"segment: {name}")
                rest = rest.replace(m.group(0), " \n ")
        # a shorter match can leave "government and  \n", which is harmless
    for metric, (_, words) in METRICS.items():
        while m := re.search(rf"\b(?:{words})(?!\w)", rest, re.I):
            before = re.findall(r"[\w&'.-]+", rest[:m.start()].split("\n")[-1])
            word = before[-1].lower().strip(".") if before else ""
            known = (not word or word in PLAIN_WORDS or word.isdigit() or re.fullmatch(r"fy'?\d+", word)
                     or find_tickers(word) or find_tickers(" ".join(before[-2:])))
            if metric == "revenue" and not known:
                return None
            if metric not in found:
                found.append(metric)
            rest = rest[:m.start()] + " and " + rest[m.end():]
    return found


def find_years(text):
    """Years in a text, without full dates like 2025-01-31 (those are for stock prices)."""
    text = re.sub(r"\d{4}-\d{2}-\d{2}", " ", text)
    years = [int(y) for y in re.findall(r"\b(20[12]\d)\b", text)]
    years += [2000 + int(y) for y in re.findall(r"\bFY ?'?(\d{2})\b", text, re.I)]
    return sorted(set(years))


def question_plan(question):
    """Arguments for get_financials if the question clearly asks for numbers we have, else None."""
    if re.search(r"\b(quarter\w*|q[1-4]|month\w*|why|risks?|how do(?:es)?|what (?:drives|drove)|sources? of|guidance|expect\w*"
                 r"|china|europe|americas|asia|japan|india|united states|international|countr\w+|regions?|customers?"
                 r"|per (?:employee|user|customer|day)|(?:revenues?|sales) from (?!fy|fiscal|its|the|\d))\b", question, re.I):
        return None
    tickers = find_tickers(question)
    metrics = find_metrics(question, tickers) if tickers else None
    if not metrics:
        return None
    years = find_years(question)
    start, end = (years[0], years[-1]) if years else (None, None)
    if len(years) < 2:
        start = None
        # the stock part of a question often says "move" or "gain", so only look near the metric
        without_stock = re.sub(r"\b(?:and |, )?(?:how|which)\b[^,?]*\b(?:stock|share price)\b.*", "", question, flags=re.I)
        if GROWTH.search(without_stock):
            start = end - 1 if end else -1  # -1 means "the year before the newest one"
    return {"companies": ", ".join(tickers), "metrics": ", ".join(metrics), "start_year": start, "end_year": end}


# ------------------------------------------------------------ making the facts
def show(metric, value):
    if metric.endswith("margin"):
        return f"{value:.2f}%"
    sign = "-" if value < 0 else ""
    if metric == "diluted_eps":
        return f"{sign}${abs(value):.2f}"
    return f"{sign}${abs(value) / 1000:.2f} billion" if abs(value) >= 1000 else f"{sign}${abs(value):.1f} million"


def metric_name(metric):
    if metric.startswith("segment: "):
        return f"{metric.removeprefix('segment: ')} revenue"
    return METRICS[metric][0]


def make_facts(tickers, metrics, start, end):
    """Sentences with the exact numbers, and the filings they came from."""
    data = load()
    facts, sources = [], []
    for metric in metrics:
        changes, latest = {}, {}
        for t in tickers:
            years = sorted(y for tt, y, m in data if tt == t and m == metric)
            name = f"{t} {metric_name(metric)}"
            if not years:
                if not metric.startswith("segment: "):
                    facts.append(f"{name}: not reported in its income statement.")
                continue
            last = end if end is not None else years[-1]
            first = last - 1 if start == -1 else start
            if last not in years:
                facts.append(f"{name}: no FY{last} number. The filings cover FY{years[0]} to FY{years[-1]}, "
                             f"and FY{years[-1]} was {show(metric, data[(t, years[-1], metric)][0])}.")
                continue
            new, filed = data[(t, last, metric)]
            sources.append(f"[{t}, {filed}, Financial Statements]")
            latest[t] = new
            if first is None or first == last:
                facts.append(f"{name}: FY{last} {show(metric, new)}.")
                continue
            if first not in years:
                facts.append(f"{name}: FY{last} {show(metric, new)}. There is no FY{first} number.")
                continue
            old = data[(t, first, metric)][0]
            text = f"{name}: FY{first} {show(metric, old)}, FY{last} {show(metric, new)}"
            way = "up" if new > old else "down"
            if metric.endswith("margin"):
                changes[t] = new - old
                text += f", {way} {abs(new - old):.2f} points."
            elif old > 0:
                changes[t] = (new / old - 1) * 100
                text += f", {way} {abs(changes[t]):.2f}% ({show(metric, abs(new - old))})."
            else:  # a percent change from a loss makes no sense
                text += f", {way} {show(metric, abs(new - old))}."
            facts.append(text)
        unit = " points" if metric.endswith("margin") else "%"
        if len(changes) > 1:
            best = max(changes, key=changes.get)
            facts.append(f"{best} had the biggest percentage gain in {metric_name(metric)}: "
                         + ", ".join(f"{t} {v:+.2f}{unit}" for t, v in sorted(changes.items(), key=lambda x: -x[1])) + ".")
        elif len(latest) > 1:
            facts.append(f"{max(latest, key=latest.get)} had the highest {metric_name(metric)}.")
    return facts, list(dict.fromkeys(sources))
