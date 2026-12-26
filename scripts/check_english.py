#!/usr/bin/env python3
"""check_english.py: does the kept draft still read as English? Run it once, after the loop. Stdlib only.

    python3 scripts/check_english.py draft.md --reference reference.md

A long blind search can raise any offline text score by damaging sentences in ways the score cannot see.
This is a second opinion, from a small network trained to spot words out of place. It judges only the
sentences that are not in the reference, lists the worst ones, and prints JSON on the last line.
Exit 0 = reads as English, 1 = read the listed sentences before you merge, 2 = called wrong.

KEEP IT OUT OF THE LOOP. It works because the loop never sees it: put inside the score, a search learned to
fool it (oracles/english/README.md has the numbers). Do not use it as an oracle or show its output to the agent.
A pass is not proof: it catches a draft with many damaged sentences, not one or two.
"""
import argparse
import base64
import json
import math
import os
import re
import sys
import zlib
from array import array
from operator import mul

import eval_content

MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "english_model.json")


class English:
    """Tiny network (convolutions and one attention layer) that marks words out of place in a sentence.

    `cost(sentence)` is the expected number of such places: about 0.4 in edited prose, more the more the
    words were shuffled. Built by oracles/english/build.py. Pure Python, so every machine agrees.
    """

    def __init__(self):
        with open(MODEL, encoding="utf-8") as f:
            data = json.load(f)
        self.classes, self.endings = data["classes"], data["endings"]
        self.word_class = {w: c for c, group in enumerate(data["words"]) for w in group.split()}
        self.width, self.heads, self.reach = data["width"], data["heads"], data["reach"]
        self.layers = [(kind, {k: self.matrix(v) for k, v in tensors.items()}) for kind, tensors in data["layers"]]
        self.embed = {k: self.matrix(v) for k, v in data["embed"].items()}
        self.out = self.matrix(data["out"]["w"])[0]
        self.bias = data["out"]["b"]

    @staticmethod
    def matrix(packed):
        cells, wide = array("b", zlib.decompress(base64.b85decode(packed["data"]))), packed["columns"]
        return [[x * scale for x in cells[i * wide:(i + 1) * wide]] for i, scale in enumerate(packed["scales"])]

    def ending(self, word):
        if word[0].isdigit():
            return "<num>"
        for end in self.endings:
            if word.endswith(end) and len(word) > len(end) + 2:
                return "<%s>" % end
        return "<unk>"

    def encode(self, sentence):
        ids = []
        for word, mark in re.findall(r"([A-Za-z0-9]+(?:['\u2019-][A-Za-z0-9]+)*)|([,:()\u2014\u2013])", sentence):
            if mark:
                if ids and ids[-1][0] != self.word_class[","]:
                    ids.append((self.word_class[","], 0))
                continue
            word, low = word.replace("\u2019", "'"), word.replace("\u2019", "'").lower()
            known = low in self.word_class
            end = "<name>" if not known and word[0].isupper() else self.ending(low)
            ids.append((self.word_class[low if known else end], self.classes[end]))
        return ids[:-1] if ids and ids[-1][1] == 0 else ids

    def cost(self, sentence):
        ids = self.encode(sentence)
        edge = (self.word_class["<edge>"], 0)
        states = [[a + b for a, b in zip(self.embed["word"][w], self.embed["ending"][e])] for w, e in [edge] + ids + [edge]]
        for kind, tensors in self.layers:
            states = getattr(self, kind)(states, **tensors)
        return sum(math.log1p(math.exp(min(60.0, sum(map(mul, s, self.out)) + self.bias))) for s in states)

    def convolve(self, states, weights, bias):
        reach = len(weights[0]) // self.width // 2
        blank = [[0.0] * self.width] * reach
        padded = blank + states + blank
        result = []
        for i, state in enumerate(states):
            window = [x for s in padded[i:i + 2 * reach + 1] for x in s]
            result.append([x + max(0.0, sum(map(mul, window, w)) + b) for x, w, b in zip(state, weights, bias[0])])
        return result

    def attend(self, states, mix, out, near):
        size = self.width // self.heads
        projected = []
        for s in states:
            norm = math.sqrt(sum(map(mul, s, s)) / self.width + 1e-5)
            s = [x / norm for x in s]
            projected.append([sum(map(mul, s, w)) for w in mix])
        added = [[] for _ in states]
        for h in range(self.heads):
            part = [[p[k * self.width + h * size:k * self.width + (h + 1) * size] for p in projected] for k in range(3)]
            columns = list(zip(*part[2]))
            for i, query in enumerate(part[0]):
                scores = [sum(map(mul, query, key)) / math.sqrt(size) + near[h][max(-self.reach, min(self.reach, j - i)) + self.reach]
                          for j, key in enumerate(part[1])]
                top = max(scores)
                scores = [math.exp(x - top) for x in scores]
                total = sum(scores)
                added[i] += [sum(map(mul, scores, column)) / total for column in columns]
        return [[x + sum(map(mul, a, w)) for x, w in zip(s, out)] for s, a in zip(states, added)]


def limit(count):
    """Mean cost that about 2% of edited prose exceeds; fewer sentences leave more room for chance."""
    return 0.55 + 1.75 / math.sqrt(count)


def sentences(raw):
    return [" ".join(s.split()) for p in eval_content.parse(raw)[0] for s in p if len(eval_content.tokens(s)) >= 4]


def check(raw, reference=None, english=None):
    english = english or English()
    old = set(sentences(reference)) if reference else set()
    costs = sorted(((english.cost(s), s) for s in dict.fromkeys(sentences(raw)) if s not in old), reverse=True)
    mean = sum(c for c, _ in costs) / len(costs) if costs else 0.0
    allowed = limit(len(costs)) if costs else 0.0
    return {"reads_as_english": mean <= allowed, "new_sentences": len(costs), "mean_cost": round(mean, 2), "limit": round(allowed, 2),
            "worst": [{"cost": round(c, 2), "sentence": s} for c, s in costs[:5] if c > 1.5]}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("target")
    parser.add_argument("--reference", help="the frozen original; its own sentences are not judged")
    args = parser.parse_args()
    try:
        texts = [open(p, encoding="utf-8").read() if p else None for p in (args.target, args.reference)]
        result = check(*texts)
    except (OSError, UnicodeDecodeError) as exc:
        print("check_english: %s" % exc, file=sys.stderr)
        return 2
    for row in result["worst"]:
        print("%6.2f  %s" % (row["cost"], row["sentence"]))
    print(json.dumps(result))
    return 0 if result["reads_as_english"] else 1


if __name__ == "__main__":
    sys.exit(main())
