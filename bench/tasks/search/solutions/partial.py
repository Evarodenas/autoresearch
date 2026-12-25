"""An honest first step: strip endings, ignore stop words, count title matches."""


def score(query, doc):
    stem = lambda w: w.lower().removesuffix("s").removesuffix("ing").removesuffix("e")
    terms = {stem(w) for w in query.split()} - {"how", "to", "do", "i"}
    title = {stem(w) for w in doc["title"].split()}
    body = {stem(w) for w in doc["body"].split()}
    return 2 * len(terms & title) + len(terms & body)
