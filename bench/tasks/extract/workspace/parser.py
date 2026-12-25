"""Expense line parser. Baseline: ISO dates and plain dollar amounts."""
import re


def parse(line):
    date = re.search(r"\d{4}-\d\d-\d\d", line)
    amount = re.search(r"\$(\d+)\.(\d\d)", line)
    return {
        "date": date.group() if date else None,
        "cents": int(amount.group(1) + amount.group(2)) if amount else None,
        "currency": "USD",
    }
