"""Reference: cut the date out, then find the number that touches a currency mark."""
import re

MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
DATES = [
    (r"\b(\d{4})[-/](\d\d)[-/](\d\d)\b", "ymd"),
    (r"\b(\d\d?)[/.](\d\d?)[/.](\d{4}|\d\d)\b(?!,\d)", "dmy"),
    (r"\b(\d\d?) ([A-Za-z]{3,9}) (\d{4})\b", "dmy"),
    (r"\b([A-Za-z]{3,9}) (\d\d?)(?:st|nd|rd|th)?, (\d{4})\b", "mdy"),
]
NUM = r"\d{1,3}(?:([,. ])\d{3})(?:\1\d{3})*(?:[.,]\d\d)?|\d+(?:[.,]\d\d)?"
CUR = r"[$€£]|\b(?:USD|EUR|GBP)\b"
AMOUNT = re.compile(rf"(?P<neg>[-(])?(?:(?P<c1>{CUR})\s?(?P<n1>{NUM.replace(chr(92) + '1', '(?P=s1)').replace('([,. ])', '(?P<s1>[,. ])')})"
                    rf"|(?P<n2>(?<![\d.,]){NUM.replace(chr(92) + '1', '(?P=s2)').replace('([,. ])', '(?P<s2>[,. ])')})\s?(?P<c2>[$€£]|(?:USD|EUR|GBP)\b))"
                    rf"\)?(?P<cr> CR\b)?", re.I)
CODES = {"$": "USD", "€": "EUR", "£": "GBP"}


def parse(line):
    date = None
    for pattern, order in DATES:
        for m in re.finditer(pattern, line):
            part = dict(zip(order, m.groups()))
            month = part["m"] if part["m"].isdigit() else MONTHS.get(part["m"][:3].lower())
            if month and 1 <= int(month) <= 12 and 1 <= int(part["d"]) <= 31:
                year = int(part["y"]) + (2000 if len(part["y"]) == 2 else 0)
                date = f"{year}-{int(month):02d}-{int(part['d']):02d}"
                line = line[:m.start()] + "|" + line[m.end():]
                break
        if date:
            break
    m = AMOUNT.search(line)
    if not m:
        return {"date": date, "cents": None, "currency": None}
    text, cur = m["n1"] or m["n2"], (m["c1"] or m["c2"]).upper()
    digits = re.sub(r"\D", "", text)
    cents = int(digits) * (1 if re.search(r"[.,]\d\d$", text) else 100)
    return {"date": date, "cents": -cents if m["neg"] or m["cr"] else cents, "currency": CODES.get(cur, cur)}
