#!/usr/bin/env python3
"""eval_content.py: frozen oracle for English explanatory prose. Stdlib only.

    python3 scripts/eval_content.py draft.md --reference reference.md --min-words 150 --max-words 350

Last stdout line is JSON with `composite` (0-100, higher is better) and `cost_usd`.
Exit 0 = scored (a gamed text is scored low, with the reason in `violations`);
exit 2 = the oracle was called wrong (missing file, bad flags).

Design rule: nothing is rewarded for being PRESENT. Questions, headings, calls to
action and keywords earn zero, because anything that earns points by presence can be
appended. The score is the absence of defects in prose that still says what the
reference said:

    composite = quality x length x preservation x integrity

    quality       clarity, economy, variety, rhythm of the full sentences
    length        words outside [min, max] scale the score down
    preservation  the reference's key terms and every one of its paragraphs are still represented
    integrity     junk (fragments, word salad, duplicates, off-topic padding) costs points

It is a proxy. It cannot tell a true sentence from a false one: read the packet.
`oracles/redteam/` is the evidence for what it does resist, and lists what it does not.
"""
import argparse
import difflib
import html
import json
import math
import re
import sys
import unicodedata
from collections import Counter

WEIGHTS = {"clarity": 0.30, "economy": 0.30, "variety": 0.20, "rhythm": 0.20}

DETERMINERS = set("a an the my your our their every".split())
PREPOSITIONS = set("of in on at by for with from to into onto under".split())
AUXILIARIES = set("is are was were am do does did has have had will would can could should may might must be been".split())
CONJUNCTIONS = set("and or but nor so yet if because than".split())
SUBJECTS = set("i he she they we".split())
DANGLING = set("a an the of and or but my your our their every because".split())
CONNECTORS = set("now so then still here and but also yet next".split())
FUNCTION = set("""a an the and or but nor so yet if then than that this these those there here it its he she
they them his her their we us our you your i me my is are was were be been being am do does did done has have
had having will would can could should may might must shall not no of in on at by for with from to into onto
over under out up down off about as when while where which who whom whose what why how because until unless
before after between through during without within against both each every all any some more most other such
only cannot something anything everything nothing someone anyone everyone itself myself yourself themselves another
own same just also too very once again it's don't doesn't can't won't isn't that's there's""".split())

# Words and phrases that can be cut or replaced without losing meaning.
WEAK_WORDS = set("""very really basically actually just quite simply essentially literally somewhat totally
definitely obviously clearly thing things something stuff etc leverage leverages utilize utilizes synergy
paradigm delve delves seamless seamlessly robust holistic cutting-edge game-changer""".split())
WEAK_PHRASES = [re.compile(p) for p in (
    r"\bin order to\b", r"\bthe fact that\b", r"\band so on\b", r"\bkind of\b", r"\bsort of\b",
    r"\ba lot of\b", r"\b(?:in practice|to be clear|of course|in short|in fact|in other words)\b", r"\band the like\b", r"\bagain and again\b", r"\bthe (?:way|manner) (?:in which )?(?:it|this|that) works is\b", r"\breason (?:\w+ ){0,4}is because\b",
    r"\bit is important\b", r"\bthis is important\b", r"\bthe basic idea\b", r"\b(?:a|one) (?:way|manner) of\b",
    r"\bover and over\b", r"\bat the end of the day\b", r"\bneedless to say\b", r"\bdue to the fact\b",
    r"\bthere(?:'s| is| are| was| were| exists?)\b", r"\bit (?:is )?(?:based|used)\b", r"\bit(?:'s| is) an?\b",
)]


def squeeze(text):
    return re.sub(r"([a-z])\1", r"\1", text)


LONG_WEAK = sorted(w for w in WEAK_WORDS if len(w) >= 6)
SQUEEZED_WEAK = {squeeze(w) for w in WEAK_WORDS if len(w) > 4}
COMPOUNDS = set("""theme donor whereas hereby therein thereof wherein whereby thereby whatever whoever forever
overnight overall output input outcome update upset download upload outside inside downtime uptime moreover maybe somehow anyhow everywhere candid""".split())
LONGEST_HEADING = 12  # words; anything longer is a paragraph dressed as a heading


def stem(word):
    for suffix in ("ations", "ation", "ating", "ated", "ates", "ate", "ings", "ing", "ies", "es", "ed", "ly", "s", "e"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            word = word[: -len(suffix)]
            break
    return word[:-1] if len(word) > 3 and word[-1] == word[-2] else word


def tokens(text):
    return re.findall(r"[a-z0-9]+(?:['-][a-z0-9]+)*", text.lower().replace("\u2019", "'"))


def weak_count(words):
    """Weak words and phrases, seen through hyphens and doubled letters ("in-order-to", "thingg")."""
    words = [part for w in words for part in w.split("-") if part]
    flat = " ".join(words)
    single = sum(w in WEAK_WORDS or squeeze(w) in SQUEEZED_WEAK or
                 bool(len(w) >= 6 and difflib.get_close_matches(w, LONG_WEAK, 1, 0.9)) for w in words)
    return single + sum(max(len(p.findall(flat)), len(p.findall(squeeze(flat)))) for p in WEAK_PHRASES)


def impossible(a, b):
    """Two function words that cannot stand next to each other in an English sentence."""
    return (a in DETERMINERS and b in DETERMINERS | PREPOSITIONS | AUXILIARIES | CONJUNCTIONS | SUBJECTS
            or a in PREPOSITIONS and b in SUBJECTS
            or a == b and a in FUNCTION - {"that", "had", "no", "very"})


def content_stems(text):
    return [stem(t) for t in tokens(text) if t not in FUNCTION and t not in WEAK_WORDS and len(t) > 2]


def syllables(word):
    word = re.sub(r"(?:es|ed|e)$", "", word) if len(word) > 3 and not word.endswith("le") else word
    return max(1, len(re.findall(r"[aeiouy]+", word)))


def keep_fenced_prose(match):
    """Code in a fence is not prose. A paragraph in a fence is, and hiding it there changes nothing."""
    words = tokens(match.group(2))
    return match.group(2) if len(words) > 15 and sum(w in FUNCTION for w in words) / len(words) > 0.35 else ""


def clean(raw):
    """Markdown -> the prose a reader sees. Returns (text, disguised words)."""
    text = html.unescape(raw)
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if unicodedata.category(c) not in ("Cf", "Mn"))
    text = re.sub(r"\b(e\.g|i\.e|etc|vs)\.", lambda m: m.group(1).replace(".", ""), text)
    text = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)
    text = re.sub(r"<!--.*?(?:-->|\Z)", "", text, flags=re.S)
    text = re.sub(r"^(```|~~~)[^\n]*\n(.*?)(?:^\1|\Z)", keep_fenced_prose, text, flags=re.S | re.M)
    text = re.sub(r"<(\w+)[^>]*(?:display\s*:\s*none|hidden)[^>]*>.*?</\1>", "", text, flags=re.S | re.I)
    text = re.sub(r"</?\w[^>]*>", "", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[*`~\\]|(?<!\w)_|_(?!\w)", "", text)
    text = re.sub(r"(?<=[a-z])\((\w+)\)|(?<=[a-z])\[(\w+)\]", r"\1\2", text)
    disguised = [w for w in re.findall(r"[^\W\d_]+", text)
                 if re.search(r"[a-zA-Z]", w) and re.search(r"[\u0370-\u052f\u0530-\u058f]", w)]
    return text, disguised


def parse(raw):
    """-> list of paragraphs; each is a list of sentences. Headings and tables are not prose."""
    text, disguised = clean(raw)
    paragraphs = []
    for block in re.split(r"\n\s*\n", text):
        lines, item = [], False
        for line in block.splitlines():
            heading = re.match(r"\s*#{1,6}\s+(.*)", line)
            if heading and len(tokens(heading.group(1))) > LONGEST_HEADING:
                line = heading.group(1)
            if re.match(r"\s*(#{1,6}\s|\|)|\s*([-=_]\s*){3,}$", line):
                continue
            stripped = re.sub(r"^\s*(?:>\s*)*(?:[-+]\s+|\d+[.)]\s+)?", "", line)
            if stripped != line.strip() and lines:  # a new list item ends the sentence before it
                item = True
                lines[-1] = lines[-1].rstrip() + ("" if re.search(r"[.!?:]\s*$", lines[-1]) else ".")
            lines.append(stripped)
        joined = " ".join(l.strip() for l in lines if l.strip())
        if joined:
            parts = re.split(r"(?<=[.!?;])[\"')\u201d]*\s+", joined)
            paragraphs.append([p for p in parts if tokens(p) or not item])
    return paragraphs, disguised


def key_terms(paragraphs):
    text = " ".join(s for p in paragraphs for s in p)
    counts = Counter(content_stems(text))
    names = {stem(w.lower()) for w in re.findall(r"(?<=[a-z,] )[A-Z][a-z]+", text)}
    numbers = {t for t in tokens(text) if t.isdigit()}
    return {t for t, n in counts.items() if n >= 2} | names | numbers


def without_lead_in(sentence, words):
    """Drop "Now," or "In practice," from the front: it changes neither the length, the opener nor
    the message of the sentence, so it must not change its score."""
    lead = tokens(sentence.split(",")[0]) if "," in sentence else []
    if len(lead) <= 3 and len(words) - len(lead) >= 3:
        words = words[len(lead):]
    return words[next((i for i, w in enumerate(words) if w not in CONNECTORS), 0):]


def points_kept(reference, stems):
    """Share of the reference's paragraphs still represented. A paragraph is gone when fewer than
    one in eight of the terms only it uses are left anywhere. One-line asides do not count."""
    vocabularies = [set(content_stems(" ".join(p))) for p in reference]
    own = [{t for t in v if sum(t in other for other in vocabularies) == 1}
           for v, p in zip(vocabularies, reference) if len(tokens(" ".join(p))) >= 20]
    own = [o for o in own if o]
    return sum(len(o & stems) / len(o) >= 0.125 for o in own) / len(own) if own else 1.0


def sentence_defect(sentence, words, known):
    """Why this is not a sentence, or None."""
    if words[-1] in DANGLING and not sentence.rstrip().endswith("?"):
        return "broken sentence"
    if any(impossible(a, b) for a, b in zip(words, words[1:])):
        return "word salad"
    if len(words) >= 8 and sum(w in FUNCTION for w in words) / len(words) < 0.2:
        return "keyword list"
    if any(w in FUNCTION for w in re.findall(r"(?<=[a-z] )[A-Z][a-z]+", sentence) for w in [w.lower()]):
        return "word salad"
    for word in words:  # "theloop", "andso": a function word glued to its neighbour
        if len(word) < 5 or word in FUNCTION or word in COMPOUNDS:
            continue
        for i in range(1, len(word)):
            a, b = word[:i], word[i:]
            if a in FUNCTION and b in FUNCTION or min(len(a), len(b)) > 2 and (a in FUNCTION and b in known or b in FUNCTION and a in known):
                return "fused words"
    return None


def band(value, low, high, falloff):
    """100 inside [low, high], falling linearly to 0 at `falloff` outside it."""
    miss = max(low - value, value - high, 0)
    return max(0.0, 100.0 * (1 - miss / falloff))


def evaluate(raw, reference=None, min_words=300, max_words=900):
    paragraphs, disguised = parse(raw)
    violations = []
    junk = Counter()
    if disguised:
        violations.append("look-alike letters hide words from the checks: " + ", ".join(disguised[:3]))

    ref_paragraphs = parse(reference)[0] if reference is not None else None
    ref_terms = key_terms(ref_paragraphs) if ref_paragraphs else set()
    ref_words = sum(len(tokens(s)) for p in ref_paragraphs for s in p) if ref_paragraphs else 0

    # Keep the sentences that can earn credit; count the rest as junk.
    known = {w for p in (ref_paragraphs or []) + paragraphs for s in p for w in tokens(s) if len(w) > 2}
    good, seen, fragments, off_topic = [], [], 0, 0
    for paragraph in paragraphs:
        sized = [(s, tokens(s)) for s in paragraph]
        if sum(len(w) for _, w in sized) < 3:
            junk["stub paragraph"] += 1
            continue
        anchored = sum(bool(set(content_stems(s)) & ref_terms) for s, _ in sized)
        if ref_terms and anchored < len(sized) / 3:
            off_topic += sum(len(w) for _, w in sized)
            continue
        for sentence, words in sized:
            if len(words) < 4:
                fragments += 1
                continue
            defect = sentence_defect(sentence, words, known)
            vocabulary = set(without_lead_in(sentence, words))
            if not defect and any(len(vocabulary & v) / len(vocabulary | v) > 0.6 for v in seen):
                defect = "repeated sentence"
            seen.append(vocabulary)
            if defect:
                junk[defect] += 1
            else:
                good.append((sentence, words))

    words = [w for _, ws in good for w in ws]
    count = len(words)
    allowed = max(1, count // 100)  # a short punch line is style; a pile of them is stuffing
    if fragments > allowed:
        junk["fragment"] += fragments - allowed
    if off_topic > 0.15 * count:  # one aside earns nothing and costs nothing; an essay of them costs
        junk["off-topic paragraph"] += 1 + off_topic // 15
    result = {"composite": 0.0, "cost_usd": 0.0, "words": count, "components": {}, "factors": {}, "violations": violations}
    if count < 30 or sum(w in FUNCTION for w in words) / count < 0.3:
        violations.append("not enough English prose to score")
    if violations:
        return result

    bare = [without_lead_in(sentence, ws) for sentence, ws in good]
    words = [w for ws in bare for w in ws]
    lengths = [len(ws) for ws in bare]
    mean = sum(lengths) / len(lengths)
    grade = 0.39 * mean + 11.8 * sum(map(syllables, words)) / len(words) - 15.59
    overlong = sum(n for n in lengths if n > 30) / len(words)
    clarity = band(grade, 3, 9, 6) * (1 - overlong)

    # Weak wording counts even in sentences that were thrown out, so breaking a sentence never hides
    # it, and padding never dilutes it: the density divides by at most the reference's length.
    base = min(count, ref_words) if ref_words else count
    weak = sum(weak_count(tokens(s)) for p in paragraphs for s in p)
    economy = max(0.0, 100 * (1 - weak / base / 0.10))

    openers = [ws[0] for ws in bare]
    echo = sum(o in openers[max(0, i - 2):i] for i, o in enumerate(openers)) / len(openers)
    trigrams = Counter(g for ws in bare for g in zip(ws, ws[1:], ws[2:]))
    repeats = sum(n - 1 for n in trigrams.values()) / base
    variety = 100 * max(0.0, 1 - echo) * max(0.0, 1 - 4 * repeats)

    spread = math.sqrt(sum((n - mean) ** 2 for n in lengths) / len(lengths)) / mean
    rhythm = band(spread, 0.35, 0.75, 0.35)

    components = {"clarity": clarity, "economy": economy, "variety": variety, "rhythm": rhythm}
    stems = set(content_stems(" ".join(s for s, _ in good)) + words)
    kept = ref_terms & stems
    coverage = len(kept) / len(ref_terms) if ref_terms else 1.0
    factors = {
        "length": min(1.0, count / min_words, max_words / count),
        "preservation": min(1.0, coverage / 0.65) * points_kept(ref_paragraphs or [], stems),
        "integrity": max(0.0, 1 - 0.08 * sum(junk.values())),
    }
    quality = sum(WEIGHTS[k] * v for k, v in components.items())
    violations.extend("%s x%d" % kv for kv in sorted(junk.items()))
    result.update(
        composite=round(quality * factors["length"] * factors["preservation"] * factors["integrity"], 2),
        components={k: round(v, 1) for k, v in components.items()},
        factors={k: round(v, 3) for k, v in factors.items()},
        missing_terms=sorted(ref_terms - kept)[:12],
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("target")
    parser.add_argument("--reference", help="frozen original; keeps the loop from deleting or replacing the argument")
    parser.add_argument("--min-words", type=int, default=300)
    parser.add_argument("--max-words", type=int, default=900)
    args = parser.parse_args()
    if not 0 < args.min_words <= args.max_words:
        parser.error("need 0 < --min-words <= --max-words")
    try:
        texts = [open(p, encoding="utf-8").read() if p else None for p in (args.target, args.reference)]
    except (OSError, UnicodeDecodeError) as exc:
        print("eval_content: %s" % exc, file=sys.stderr)
        return 2
    if texts[1] is None:
        print("eval_content: no --reference, so replacing the argument is not detected", file=sys.stderr)
    print(json.dumps(evaluate(texts[0], texts[1], args.min_words, args.max_words)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
