"""Help-centre ranker. Baseline: count query words that appear in the body."""


def score(query, doc):
    body = doc["body"].lower()
    return sum(word in body for word in query.lower().split())
