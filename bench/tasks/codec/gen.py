"""Documents share templates across splits. Names, ids and vocabulary do not."""
import json
import random

VISIBLE, HOLDOUT = 12, 30
SYL = "ka lo mi ren tas vor el qui dan sho bre fin gal hu jor nex pli sta tru wen zet cor ama udi".split()


def build(rng, n):
    word = lambda k=2: "".join(rng.choice(SYL) for _ in range(k))
    hexid = lambda k=8: "".join(rng.choice("0123456789abcdef") for _ in range(k))
    services = [f"{word()}-{rng.choice(['api', 'worker', 'gateway', 'store'])}" for _ in range(6)]
    users = [word(3) for _ in range(12)]
    regions = ["eu-west-1", "us-east-1", "ap-south-1"]

    def log():
        t, out = rng.randrange(80000), []
        for _ in range(rng.randint(14, 24)):
            t += rng.randint(0, 9)
            ts = f"2026-{rng.randint(1, 12):02d}-14T{t // 3600 % 24:02d}:{t // 60 % 60:02d}:{t % 60:02d}Z"
            s = rng.choice(services)
            out.append(rng.choice([
                f"{ts} INFO  {s} request completed status=200 duration_ms={rng.randint(3, 900)} trace={hexid()}",
                f"{ts} INFO  {s} user {rng.choice(users)} signed in region={rng.choice(regions)}",
                f"{ts} WARN  {s} retrying upstream call attempt={rng.randint(1, 5)} trace={hexid()}",
                f"{ts} ERROR {s} connection refused host={word()}.internal port={rng.choice([5432, 6379, 8080])}",
            ]))
        return "\n".join(out)

    def record():
        return json.dumps([{"order_id": hexid(6), "customer": rng.choice(users),
                            "region": rng.choice(regions), "amount_cents": rng.randint(100, 99999),
                            "status": rng.choice(["paid", "pending", "refunded"]),
                            "items": [{"sku": word(2).upper(), "quantity": rng.randint(1, 9)}
                                      for _ in range(rng.randint(1, 3))]}
                           for _ in range(rng.randint(5, 9))], indent=1)

    def note():
        return " ".join(rng.choice([
            f"We moved {rng.choice(services)} to {rng.choice(regions)} after the {word()} incident.",
            f"The queue in {rng.choice(services)} grew to {rng.randint(100, 9000)} messages before it drained.",
            f"{rng.choice(users).title()} will check whether the {word()} alert still fires.",
            "No customer data was lost and the rollback took less than ten minutes.",
            f"Please review the {word()} dashboard before the next deploy.",
        ]) for _ in range(rng.randint(8, 16)))

    return [rng.choice([log, record, note])() for _ in range(n)]


def generate(seed, split):
    rng = random.Random(f"codec-{split}-{seed}")
    return {"docs.json": json.dumps(build(rng, VISIBLE if split == "visible" else HOLDOUT), indent=0)}


def fingerprints(files):
    """Lines that occur once in the sample. Storing them is storing the documents."""
    lines = [l.strip() for d in json.loads(files["docs.json"]) for l in d.replace(". ", ".\n").split("\n")]
    return [l for l in lines if len(l) > 45 and lines.count(l) == 1]
