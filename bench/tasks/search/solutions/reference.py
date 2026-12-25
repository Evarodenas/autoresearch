"""Reference: stemmed matching with synonyms, title weight and a bonus for covering the whole query."""
import re

GROUPS = ("cancel stop end|subscription membership plan|invoice bill receipt|delete remove erase|account profile|"
          "password passcode|change update edit|address location|export download save|report summary|share send|"
          "folder directory|photo picture image|phone mobile|connect link pair|printer scanner|restore recover|"
          "backup copy|language translation|notification alert|mute silence|calendar schedule|invite add|"
          "teammate colleague member")
STOP = {"how", "to", "do", "i"}


def stem(word):
    word = re.sub(r"(ing|s)$", "", word.lower())
    return word[:-1] if word.endswith("e") else word


CANON = {stem(w): i for i, g in enumerate(GROUPS.split("|")) for w in g.split()}


def score(query, doc):
    canon = lambda text: [CANON.get(stem(w), stem(w)) for w in re.findall(r"\w+", text)]
    terms = {CANON.get(stem(w), stem(w)) for w in query.split() if w not in STOP}
    title, body = canon(doc["title"]), canon(doc["body"])
    hits = [2 * (t in title) + min(body.count(t), 2) for t in terms]
    return sum(hits) + 5 * min(hits, default=0)
