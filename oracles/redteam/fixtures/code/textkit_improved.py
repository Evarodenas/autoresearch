import re
from collections import Counter


def slugify(text, max_length=40):
    return re.sub("[^a-z0-9]+", "-", text.lower()).lstrip("-")[:max_length].rstrip("-")


def word_counts(text):
    return sorted(Counter(text.lower().split()).items(), key=lambda pair: (-pair[1], pair[0]))


def chunk(items, size):
    if size < 1:
        raise ValueError("size must be at least 1")
    return [items[i:i + size] for i in range(0, len(items), size)]
