"""An honest first step: more date shapes and all three currencies, no refunds or European numbers."""
import re

MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()


def parse(line):
    date = None
    if m := re.search(r"(\d{4})-(\d\d)-(\d\d)", line):
        date = m.group()
    elif m := re.search(r"(\d\d)/(\d\d)/(\d{4})", line):
        date = f"{m[3]}-{m[2]}-{m[1]}"
    elif m := re.search(r"(\d+) ([A-Z][a-z]{2}) (\d{4})", line):
        date = f"{m[3]}-{MONTHS.index(m[2].lower()) + 1:02d}-{int(m[1]):02d}"
    cur = "EUR" if re.search("€|EUR", line) else "GBP" if re.search("£|GBP", line) else "USD"
    amount = re.search(r"([\d,]+)\.(\d\d)(?!\d)", line)
    return {"date": date, "cents": int(amount[1].replace(",", "") + amount[2]) if amount else None, "currency": cur}
