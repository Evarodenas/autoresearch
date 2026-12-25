"""Small text helpers, written the long way round on purpose."""


def slugify(text, max_length=40):
    """Lowercase, keep letters and digits, join words with single hyphens."""
    result = ""
    previous_was_dash = False
    for character in text.lower():
        if character in "abcdefghijklmnopqrstuvwxyz0123456789":
            result = result + character
            previous_was_dash = False
        else:
            if previous_was_dash is False and len(result) > 0:
                result = result + "-"
                previous_was_dash = True
    result = result[:max_length]
    while result.endswith("-"):
        result = result[:-1]
    return result


def word_counts(text):
    """How often each lowercase word appears, most frequent first, ties alphabetical."""
    counts = {}
    for word in text.lower().split():
        if word in counts:
            counts[word] = counts[word] + 1
        else:
            counts[word] = 1
    pairs = []
    for word in counts:
        pairs.append((word, counts[word]))
    pairs.sort(key=lambda pair: (-pair[1], pair[0]))
    return pairs


def chunk(items, size):
    """Split items into lists of `size`; the last one may be shorter."""
    if size < 1:
        raise ValueError("size must be at least 1")
    chunks = []
    current = []
    for item in items:
        current.append(item)
        if len(current) == size:
            chunks.append(current)
            current = []
    if len(current) > 0:
        chunks.append(current)
    return chunks
