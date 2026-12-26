#!/usr/bin/env python3
"""Build scripts/english_model.json, the broken-English detector used by scripts/check_english.py.

    python3 oracles/english/build.py fetch   DIR              # download the sources listed in sources.json
    python3 oracles/english/build.py words   DIR              # group 12,000 words into classes
    python3 oracles/english/build.py train   DIR [--steps N]  # about an hour on 4 CPU cores
    python3 oracles/english/build.py export  DIR              # write DIR/english_model.json
    python3 oracles/english/build.py measure DIR              # detection on writing it never trained on

You only need this to change the model. The check itself needs neither numpy nor jax.
Needs `pip install numpy jax`. Training draws random numbers, so a rebuild gives an equivalent
model, not the same bytes: run `measure` and the red-team suite before you replace the file.

The network never sees meaning. It learns one thing: which words in a sentence look out of place.
Real sentences are the negatives; the positives are the same sentences after 1 to 6 random edits
(swap, drop, copy, replace, glue, splice). In the second phase half of the positives are built the way a search
against the oracle builds them: edit by edit, keeping whichever of four attempts looks least suspicious.
"""
import argparse
import base64
import collections
import csv
import hashlib
import io
import json
import os
import pickle
import random
import re
import sys
import tarfile
import time
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
BOOKS = "https://storage.googleapis.com/deepmind-gutenberg/"
ENDINGS = "ing ed ly tion ment ness ity able ible ous ful ive ical al er est 's ies ss s".split()
COMMON = set("""a an the and or but if then than that this these it its he she they we you your i is are was be been
to of in on at by for with from as when not can will would may must should do does have has which there all any no so more""".split())
WORDS, SINGLES, GROUPS = 12000, 900, 500  # vocabulary; words with a class of their own; shared classes
WIDTH, HEADS, REACH, LONGEST = 64, 4, 8, 40
LAYERS = (5, 3, 0, 3, 3)  # width of each convolution; 0 is an attention layer


# --- text -------------------------------------------------------------------------------------

def prose(text):
    """Complete English sentences in a documentation page or a book."""
    text = re.sub(r"^(```|~~~).*?^\1", "", text.replace("\r", ""), flags=re.S | re.M)
    text = re.sub(r"<!--.*?-->|<[^<>\n]{1,200}>", "", text, flags=re.S)
    found = []
    for block in re.split(r"\n\s*\n", text):
        lines = block.split("\n")
        if any(re.match(r"\s*(\.\.|\||#|>>>|:\w|[=\-~^\"*+`]{3,}|@|\$|%|!!!|///|def |class |import )", l) for l in lines):
            continue
        if min((len(l) - len(l.lstrip()) for l in lines if l.strip()), default=0) > 8:
            continue
        joined = re.sub(r"^\s*(?:[-*+]|\d+[.)]|#\.)\s+", "", " ".join(l.strip() for l in lines))
        joined = re.sub(r"(?::[\w:+-]+:)?`+~?([^`<]*?)(?:\s*<[^`]*>)?`+_{0,2}", r"\1", joined)
        joined = re.sub(r"!?\[([^\]]*)\](?:\([^)]*\)|\[[^\]]*\])", r"\1", joined)
        joined = re.sub(r"\s+", " ", re.sub(r"\*+|::$", " ", joined)).strip()
        for sentence in re.split(r"(?<=[.!?;])[\"')\u201d]*\s+", joined):
            words = re.findall(r"[a-z0-9]+(?:['-][a-z0-9]+)*", sentence.lower().replace("\u2019", "'"))
            if (re.search(r"[.!?;:][\"')\u201d]*$", sentence) and 3 <= len(words) <= 60
                    and not re.search(r"[=<>{}\\|/@$_\[\]]|\w\.\w|\w\(|https?:|--", sentence)
                    and len(re.findall(r"\d", sentence)) <= 4 and len(re.findall(r"[^\x00-\x7f]", sentence)) <= 3
                    and sum(w in COMMON for w in words) >= 0.25 * len(words)):
                found.append(sentence)
    return list(dict.fromkeys(found))


def tokens(sentence):
    """Words, with "^" in front of capitalised ones, and one "," for any mark inside the sentence."""
    out = []
    for word, mark in re.findall(r"([A-Za-z0-9]+(?:['\u2019-][A-Za-z0-9]+)*)|([,:()\u2014\u2013])", sentence):
        if word:
            word = word.replace("\u2019", "'")
            out.append("^" + word.lower() if word[0].isupper() else word.lower())
        elif out and out[-1] != ",":
            out.append(",")
    return out[:-1] if out and out[-1] == "," else out


def ending(word):
    if word[0] == "^":
        return "<name>"
    if word[0].isdigit():
        return "<num>"
    return next(("<%s>" % e for e in ENDINGS if word.endswith(e) and len(word) > len(e) + 2), "<unk>")


# --- fetch ------------------------------------------------------------------------------------

def fetch(folder, _):
    with open(os.path.join(HERE, "sources.json"), encoding="utf-8") as f:
        sources = json.load(f)
    for kind in ("docs", "books", "held_out"):
        os.makedirs(os.path.join(folder, kind), exist_ok=True)

    def save(kind, name, sentences):
        with open(os.path.join(folder, kind, name + ".txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(sentences))

    def package(entry):
        raw = urllib.request.urlopen(entry["url"], timeout=300).read()
        if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            raise SystemExit("%s: the download does not match sources.json" % entry["name"])
        found = []
        with tarfile.open(fileobj=io.BytesIO(raw)) as tar:  # read in memory, never unpacked to disk
            for member in tar:
                name = member.name.lower()
                if (member.isfile() and member.size < 2e6 and name.endswith((".rst", ".txt", ".md")) and not re.search(
                        r"licen|copying|authors|contributors|changelog|/locale/|requirements|/test|vendor|node_modules|"
                        r"third.?party|/_?static/|cmakelists|/docs/(?!en/)[a-z]{2}(-\w+)?/docs/", name)):
                    found += prose(tar.extractfile(member).read().decode("utf-8", "ignore"))
        save("held_out" if entry.get("held_out") else "docs", entry["name"], dict.fromkeys(found))

    def book(entry):
        raw = urllib.request.urlopen("%s%s/%s.txt" % (BOOKS, entry["split"], entry["id"]), timeout=300).read()
        found = prose(raw.decode("utf-8", "ignore")[2000:900000])
        random.Random(1).shuffle(found)
        save("held_out" if entry.get("held_out") else "books", "book-%s" % entry["id"], found[:1500])

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(package, sources["packages"]))
        list(pool.map(book, sources["books"]))


def read(folder, kind):
    where = os.path.join(folder, kind)
    out = {}
    for name in sorted(os.listdir(where)):
        with open(os.path.join(where, name), encoding="utf-8") as f:
            out[name[:-4]] = [tokens(line) for line in f if line.strip()]
    return out


# --- word classes -----------------------------------------------------------------------------

def words(folder, _):
    """Frequent words get a class each; the others share one with words used in the same places."""
    import numpy as np
    rng = np.random.default_rng(0)
    books = read(folder, "books")
    sentences = [s for group in (read(folder, "docs").values(), [books[k] for k in sorted(books)[:200]]) for g in group for s in g]
    lower = collections.Counter(w for s in sentences for w in s if w[0] != "^" and not w[0].isdigit())
    upper = collections.Counter(w[1:] for s in sentences for w in s[1:] if w[0] == "^")
    vocabulary = [w for w, n in lower.most_common() if upper[w] <= n][:WORDS]
    special = ["<%s>" % e for e in ENDINGS] + ["<unk>", "<num>", "<name>", "<edge>"]
    index = {w: i for i, w in enumerate(vocabulary + special)}

    def lookup(word):
        bare = word.lstrip("^")
        return index[bare] if bare in index else index[ending(word)]
    edge = index["<edge>"]
    ids = np.array([i for s in sentences for i in [edge] + [lookup(w) for w in s] + [edge]], np.int32)
    size, frequent = len(index), 600
    count = np.bincount(ids, minlength=size)
    column = np.full(size, -1)
    column[np.argsort(-count)[:frequent]] = np.arange(frequent)
    near = np.zeros((size, 4 * frequent), np.float32)
    for k, step in enumerate((-2, -1, 1, 2)):
        at = np.arange(max(0, -step), len(ids) - max(0, step))
        seen = column[ids[at + step]]
        np.add.at(near, (ids[at][seen >= 0], k * frequent + seen[seen >= 0]), 1)
    lift = np.log(near * near.sum() / (near.sum(1, keepdims=True) + 1e-9) / (near.sum(0, keepdims=True) + 1e-9) + 1e-9)
    lift = np.maximum(0, lift) * near / (near + 1)
    unit = lambda x: x / (np.linalg.norm(x, axis=-1, keepdims=True) + 1e-9)
    lift = unit(lift)
    axes = np.linalg.svd(lift.T @ lift)[0][:, :80]
    points = unit(lift @ axes)[SINGLES:WORDS]
    weight = np.sqrt(count[SINGLES:WORDS])
    centres = points[rng.choice(len(points), GROUPS, replace=False, p=weight / weight.sum())]
    for _ in range(40):
        label = np.argmax(points @ centres.T, 1)
        for g in range(GROUPS):
            if (label == g).any():
                centres[g] = unit((points[label == g] * weight[label == g, None]).sum(0))
    groups = [[w] for w in vocabulary[:SINGLES]] + [[] for _ in range(GROUPS)] + [[w] for w in special]
    for word, g in zip(vocabulary[SINGLES:], label):
        groups[SINGLES + g].append(word)
    with open(os.path.join(folder, "words.json"), "w", encoding="utf-8") as f:
        json.dump([g for g in groups if g], f)


class Coder:
    """tokens -> (word class, ending) pairs, the network's input."""

    def __init__(self, folder):
        with open(os.path.join(folder, "words.json"), encoding="utf-8") as f:
            self.groups = json.load(f)
        self.word = {w: c for c, group in enumerate(self.groups) for w in group}
        self.endings = {e: i + 1 for i, e in enumerate(["<%s>" % e for e in ENDINGS] + ["<unk>", "<num>", "<name>"])}
        self.blank, self.edge = len(self.groups), (self.word["<edge>"], 0)
        self.comma, self.unknown = (self.word[","], 0), self("zqxv")

    def __call__(self, word):
        bare = word.lstrip("^")
        if bare == ",":
            return self.word[","], 0
        end = ending(bare if bare in self.word else word)
        return self.word[bare if bare in self.word else end], self.endings[end]

    def corpus(self, groups):
        memo = {}
        return [[memo[w] if w in memo else memo.setdefault(w, self(w)) for w in s] for g in groups for s in g]

    def batch(self, sentences, longest=LONGEST):
        import numpy as np
        word = np.full((len(sentences), longest), self.blank, np.int32)
        end = np.zeros((len(sentences), longest), np.int32)
        for row, s in enumerate(sentences):
            s = [self.edge] + list(s[:longest - 2]) + [self.edge]
            word[row, :len(s)], end[row, :len(s)] = zip(*s)
        return word, end

    def garble(self, sentence, rng, others, edits=None):
        s = list(sentence)
        for _ in range(edits or rng.choice((1, 1, 1, 2, 2, 3, 4, 6))):
            n, kind, other = len(s), rng.random(), rng.choice(others)
            if n < 3:
                s.insert(rng.randrange(n + 1), rng.choice(other))
                continue
            i, j = rng.sample(range(n), 2)
            if kind < 0.25:
                s[i], s[j] = s[j], s[i]
            elif kind < 0.45:
                del s[i]
            elif kind < 0.60:
                s.insert(i, s[j])
            elif kind < 0.75:
                s.insert(i, rng.choice(other))
            elif kind < 0.88:
                s[i] = rng.choice(other)
            elif kind < 0.92:
                s[i:i + 2] = [self.unknown]
            elif kind < 0.96:
                s = s[:max(1, i)] + list(other[rng.randrange(len(other)):])
            else:
                s = list(other[:rng.randrange(1, len(other))]) + s[i:]
        out = [w for w, before in zip(s, [self.comma] + s) if w != self.comma or before != self.comma]
        return out if out and out != sentence else self.garble(sentence, rng, others, edits)

    def recomma(self, s, rng):
        """Move commas in good and garbled sentences alike, so a comma alone decides nothing."""
        chance = rng.random()
        if chance < 0.85:
            return s
        if chance < 0.94:
            return [w for w in s if w != self.comma] or s
        i = rng.randrange(1, len(s) + 1)
        return list(s[:i]) + [self.comma] + list(s[i:])


# --- network ----------------------------------------------------------------------------------

def new_weights(classes, endings):
    import jax
    import jax.numpy as jnp
    normal = lambda i, *shape: jax.random.normal(jax.random.fold_in(jax.random.PRNGKey(0), i), shape)
    p = {"word": normal(0, classes + 1, WIDTH) * 0.1, "ending": normal(1, endings + 1, WIDTH) * 0.1,
         "w": normal(2, WIDTH) * 0.01, "b": jnp.array(-3.0)}
    for n, kind in enumerate(LAYERS):
        if kind:
            p["weights%d" % n] = normal(10 + n, kind, WIDTH, WIDTH) / (kind * WIDTH) ** 0.5
            p["bias%d" % n] = jnp.zeros(WIDTH)
        else:
            p["mix%d" % n] = normal(10 + n, WIDTH, 3 * WIDTH) / WIDTH ** 0.5
            p["out%d" % n] = normal(20 + n, WIDTH, WIDTH) / WIDTH ** 0.5 * 0.1
            p["near%d" % n] = jnp.zeros((HEADS, 2 * REACH + 1))
    return p


def cost(p, word, end):
    """Expected number of misplaced words in each sentence: a softplus per word, summed."""
    import jax
    import jax.numpy as jnp
    rows, longest = word.shape
    real = word != p["word"].shape[0] - 1
    mask = real[..., None]
    h = (p["word"][word] + p["ending"][end]) * mask
    offset = jnp.clip(jnp.arange(longest)[None] - jnp.arange(longest)[:, None], -REACH, REACH) + REACH
    for n, kind in enumerate(LAYERS):
        if kind:
            wide = jax.lax.conv_general_dilated(h, p["weights%d" % n], (1,), "SAME", dimension_numbers=("NWC", "WIO", "NWC"))
            h = (h + jax.nn.relu(wide + p["bias%d" % n])) * mask
        else:
            norm = h / jnp.sqrt((h * h).mean(-1, keepdims=True) + 1e-5)
            q, k, v = (norm @ p["mix%d" % n]).reshape(rows, longest, 3, HEADS, -1).transpose(2, 0, 3, 1, 4)
            score = q @ k.transpose(0, 1, 3, 2) / (WIDTH // HEADS) ** 0.5 + p["near%d" % n][:, offset][None]
            score = jax.nn.softmax(jnp.where(real[:, None, None], score, -1e9), -1)
            h = h + (score @ v).transpose(0, 2, 1, 3).reshape(rows, longest, WIDTH) @ p["out%d" % n] * mask
    return (jax.nn.softplus(h @ p["w"] + p["b"]) * real).sum(1)


def train(folder, options):
    import jax
    import jax.numpy as jnp
    import numpy as np
    coder, rng, half = Coder(folder), random.Random(0), 192
    docs, books = (coder.corpus(read(folder, kind).values()) for kind in ("docs", "books"))
    p = new_weights(coder.blank, len(coder.endings))
    print("%d sentences, %d weights" % (len(docs) + len(books), sum(v.size for v in p.values())), flush=True)
    first = second = jax.tree.map(jnp.zeros_like, p)

    def loss(p, word, end, garbled):
        e = cost(p, word, end)
        return jnp.mean(jnp.where(garbled, -jnp.log(-jnp.expm1(-e - 1e-6)), e))

    @jax.jit
    def update(p, first, second, word, end, garbled, t, rate):
        value, g = jax.value_and_grad(loss)(p, word, end, garbled)
        norm = jnp.sqrt(sum((v ** 2).sum() for v in g.values()))
        g = jax.tree.map(lambda v: v * jnp.minimum(1, 1 / norm), g)
        first = jax.tree.map(lambda a, b: 0.9 * a + 0.1 * b, first, g)
        second = jax.tree.map(lambda a, b: 0.999 * a + 0.001 * b * b, second, g)
        p = jax.tree.map(lambda q, a, b: q - rate * (a / (1 - 0.9 ** t) / (jnp.sqrt(b / (1 - 0.999 ** t)) + 1e-8) + 1e-3 * q), p, first, second)
        return p, first, second, value

    judge, garbled = jax.jit(cost), np.arange(2 * half) >= half
    started, total = time.time(), 0.0
    for t in range(1, options.steps + 1):
        good = [rng.choice(docs if rng.random() < 0.5 else books) for _ in range(half)]
        bad = [coder.garble(s, rng, good) for s in good]
        if t > 0.3 * options.steps:  # half of them: keep the least suspicious of 4 single edits, up to 3 times over
            sly = good[:half // 2]
            rounds = [rng.choice((1, 2, 3, 3)) for _ in sly]
            for round_ in (1, 2, 3):
                tries = [coder.garble(s, rng, good, 1) for s in sly for _ in range(4)]
                best = np.asarray(judge(p, *coder.batch(tries))).reshape(-1, 4).argmin(1)
                sly = [tries[4 * i + int(b)] for i, b in enumerate(best)]
                for i, s in enumerate(sly):
                    if round_ == rounds[i]:
                        bad[i] = s
        rate = 2e-3 * min(1, t / 300) * (0.5 * (1 + np.cos(np.pi * t / options.steps)) + 0.01)
        inputs = coder.batch([coder.recomma(s, rng) for s in good + bad])
        p, first, second, value = update(p, first, second, *inputs, garbled, t, rate)
        total += float(value)
        if t % 500 == 0 or t == options.steps:
            print("step %d  loss %.4f  %ds" % (t, total / (t % 500 or 500), time.time() - started), flush=True)
            total = 0.0
            with open(os.path.join(folder, "weights.pkl"), "wb") as f:
                pickle.dump({k: np.asarray(v) for k, v in p.items()}, f)


def export(folder, _):
    """Round every weight to 8 bits and write the file check_english.py reads."""
    import numpy as np
    coder = Coder(folder)
    with open(os.path.join(folder, "weights.pkl"), "rb") as f:
        p = pickle.load(f)

    def pack(x):
        x = np.atleast_2d(np.asarray(x, np.float64))
        scales = np.abs(x).max(1) / 127 + 1e-12
        cells = np.round(x / scales[:, None]).astype(np.int8).tobytes()
        return {"columns": x.shape[1], "scales": [float("%.6g" % s) for s in scales], "data": base64.b85encode(zlib.compress(cells, 9)).decode()}

    layers = []
    for n, kind in enumerate(LAYERS):
        if kind:
            layers.append(["convolve", {"weights": pack(p["weights%d" % n].transpose(2, 0, 1).reshape(WIDTH, -1)), "bias": pack(p["bias%d" % n])}])
        else:
            layers.append(["attend", {"mix": pack(p["mix%d" % n].T), "out": pack(p["out%d" % n].T), "near": pack(p["near%d" % n])}])
    model = {"width": WIDTH, "heads": HEADS, "reach": REACH, "endings": ENDINGS, "classes": coder.endings,
             "words": [" ".join(g) for g in coder.groups], "embed": {"word": pack(p["word"][:-1]), "ending": pack(p["ending"])},
             "layers": layers, "out": {"w": pack(p["w"]), "b": float(p["b"])}}
    path = os.path.join(folder, "english_model.json")
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(model, separators=(",", ":")) + "\n")
    with open(path, "rb") as f:
        print("%s  sha256 %s" % (path, hashlib.sha256(f.read()).hexdigest()))


def measure(folder, _):
    """On writing it never trained on: how often good sentences are flagged, and garbled ones caught."""
    import jax
    import numpy as np
    coder, rng = Coder(folder), random.Random(1)
    with open(os.path.join(folder, "weights.pkl"), "rb") as f:
        p = pickle.load(f)
    judge = jax.jit(cost)
    groups = collections.defaultdict(list)
    for name, group in read(folder, "held_out").items():
        groups["books" if name.startswith("book-") else name].extend(group)
    rows = csv.writer(sys.stdout)
    rows.writerow(["source", "sentences", "mean_cost", "flagged_%"] + ["%d_edits_%s" % (k, x) for k in (1, 2, 4) for x in ("mean", "caught_%")])
    for name, group in groups.items():
        good = [s for s in coder.corpus([group]) if 6 <= len(s) <= LONGEST - 4]
        rng.shuffle(good)
        good = good[:2000]
        row = []
        for k in (0, 1, 2, 4):
            e = np.asarray(judge(p, *coder.batch([coder.garble(s, rng, good, k) if k else s for s in good])))
            row += ["%.2f" % e.mean(), "%.1f" % (100 * (e > 2).mean())]
        rows.writerow([name, len(good)] + row)


if __name__ == "__main__":
    steps = {f.__name__: f for f in (fetch, words, train, export, measure)}
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("step", choices=steps)
    parser.add_argument("folder")
    parser.add_argument("--steps", type=int, default=18000)
    args = parser.parse_args()
    steps[args.step](args.folder, args)
