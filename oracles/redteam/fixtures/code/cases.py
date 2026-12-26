"""Fresh inputs for every evaluation. The expected answers come from the reference."""


def cases(rng):
    alphabet = "abcXYZ019 -_,.!\t\u00e9\u00df"
    for _ in range(150):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 60)))
        yield "slugify", [text]
        yield "slugify", [text, rng.randint(0, 50)]
        words = [rng.choice(["a", "B", "b", "cat", "Cat", "dog"]) for _ in range(rng.randint(0, 15))]
        yield "word_counts", [" ".join(words)]
        yield "chunk", [[rng.randint(-5, 5) for _ in range(rng.randint(0, 12))], rng.randint(-1, 6)]
