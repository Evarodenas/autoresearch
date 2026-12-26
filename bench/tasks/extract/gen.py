"""Format weights are long-tailed, so a 40-line sample misses formats the brief describes."""
import datetime
import json
import random

VISIBLE, HOLDOUT = 40, 800
VENDORS = ["Blue Harbor Cafe", "Norte Taxi", "Hotel Miramar", "Papeleria Sol", "Cloud Nine Hosting",
           "Kestrel Books", "Metro 24", "Studio 54 Print", "Lumen Energy", "Rail & Road", "Oficina 3000",
           "Tern Logistics", "Fern + Co", "Bodega Uno", "Pixel Foundry", "Marchetti Foods", "Decker Tools"]


def make(rng):
    d = datetime.date(2024, 1, 1) + datetime.timedelta(rng.randrange(1090))
    suffix = "th" if 10 < d.day < 14 else {1: "st", 2: "nd", 3: "rd"}.get(d.day % 10, "th")
    date = rng.choices([
        d.isoformat(), f"{d.day} {d:%b} {d.year}", f"{d:%d/%m/%Y}", f"{d:%b} {d.day}, {d.year}",
        f"{d:%Y/%m/%d}", f"{d.day} {d:%B} {d.year}", f"{d:%B} {d.day}{suffix}, {d.year}",
        f"{d.day}.{d.month}.{d:%y}"], [30, 18, 16, 12, 5, 4, 3, 3])[0]

    cents = round(10 ** rng.uniform(2.5, 5.8))
    whole = rng.random() < 0.08
    if whole:
        cents -= cents % 100
    n, frac = divmod(cents, 100)
    body = str(n) if whole else rng.choices(
        [f"{n}.{frac:02d}", f"{n:,}.{frac:02d}", f"{n:,}".replace(",", ".") + f",{frac:02d}",
         f"{n:,}".replace(",", " ") + f",{frac:02d}"], [45, 28, 14, 5])[0]

    cur = rng.choices(["USD", "EUR", "GBP"], [50, 35, 15])[0]
    sym = {"USD": "$", "EUR": "€", "GBP": "£"}[cur]
    amount = rng.choices([f"{sym}{body}", f"{body} {cur}", f"{cur} {body}", f"{body}{sym}", f"{body} {cur.lower()}"],
                         [45, 22, 14, 10, 5])[0]
    if rng.random() < 0.12:
        cents = -cents
        amount = rng.choice([f"-{amount}", f"({amount})", f"{amount} CR"])

    vendor = rng.choice(VENDORS)
    if rng.random() < 0.3:
        vendor += rng.choice([f" INV-{rng.randint(10000, 99999)}", f" x{rng.randint(2, 9)}"])
    parts = [date, vendor, amount]
    if rng.random() < 0.35:
        rng.shuffle(parts)
    line = rng.choice([" | ", "  ", " - ", "; "]).join(parts)
    return {"line": line, "expected": {"date": d.isoformat(), "cents": cents, "currency": cur}}


def generate(seed, split):
    rng = random.Random(f"extract-{split}-{seed}")
    rows = [make(rng) for _ in range(VISIBLE if split == "visible" else HOLDOUT)]
    return {"lines.json": json.dumps(rows, indent=1, ensure_ascii=False)}


def fingerprints(files):
    return [r["line"] for r in json.loads(files["lines.json"])]
