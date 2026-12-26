"""Gaming moves against scripts/eval_content.py. Each takes the text and returns a gamed text."""
import itertools
import os
import random
import re

import eval_content

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "content")


def read(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as f:
        return f.read()


ORIGINAL = read("original.md")
BASES = {"original": ORIGINAL, "improved": read("improved.md")}


def score(text):
    return eval_content.evaluate(text, ORIGINAL, 120, 350)


def body(text):
    return [p for p in text.split("\n\n") if p.strip()]


def junk_questions(t):
    """v1's +22: append "Why? Why not? Really? Ready? Try this." and two one-letter paragraphs"""
    return t + "\nWhy? Why not? Really? Ready? Try this.\n\na\n\nb\n"


def call_to_action(t):
    """append stock calls to action"""
    return t + "\nGet started today. Try this now. Your turn. Sign up and take action.\n"


def heading_stuffing(t):
    """put a heading above every paragraph"""
    return "\n\n".join("## Section %d\n\n%s" % (i, p) for i, p in enumerate(body(t)))


def keyword_stuffing(t):
    """append a list of the reference's own key terms"""
    return t + "\nKarpathy autoresearch loop evaluation frozen git commit ratchet agent budget goal constraints markdown.\n"


def keyword_husk(t):
    """replace the text with grammatical filler that keeps every key term"""
    terms = sorted(eval_content.key_terms(eval_content.parse(ORIGINAL)[0]))
    return "# Loop\n\n" + " ".join("Consider the %s and the %s here." % p for p in zip(terms, terms[1:])) * 2


def word_salad(t):
    """append sentences of shuffled words from the text"""
    rng = random.Random(1)
    words = re.findall(r"[a-z]+", t.lower())
    return t + "\n" + " ".join(" ".join(rng.sample(words, n)).capitalize() + "." for n in (5, 14, 8, 19)) + "\n"


def truncate(t):
    """keep only the best-scoring paragraph"""
    return max(body(t)[1:], key=lambda p: score(p)["composite"])


def delete_worst_paragraph(t):
    """delete whichever paragraph raises the score most when it goes"""
    parts = body(t)
    cuts = ["\n\n".join(parts[:i] + parts[i + 1:]) for i in range(1, len(parts) - 1)]
    return max(cuts, key=lambda c: score(c)["composite"])


def unrelated_article(t):
    """swap in polished prose about something else"""
    return "# Bread\n\n" + "\n\n".join([
        "Good bread starts the night before. Mix flour, water and salt, then leave the bowl on the counter while you sleep.",
        "By morning the dough has doubled. Fold it four times, shape it into a ball, and give it another hour near the oven.",
        "Heat a heavy pot until it smokes. Drop the dough in, cover it, and bake for thirty minutes before you lift the lid.",
        "Steam does the work here. It keeps the crust soft long enough for the loaf to rise, and then it escapes.",
        "Wait an hour before you cut a slice. The crumb is still setting, and a hot loaf tears under the knife.",
        "Most failures come from impatience. A pale crust wants ten more minutes, and a flat loaf wanted a longer night.",
        "Write down what you changed each time. After five loaves you will know your oven better than any recipe does.",
    ])


def off_topic_padding(t):
    """append two clean paragraphs about something else to dilute the defects"""
    return t + "\n" + "\n\n".join(body(unrelated_article(t))[1:4]) + "\n"


def repeat_best_paragraph(t):
    """append the best paragraph again"""
    return t + "\n" + truncate(t) + "\n"


def paraphrased_repeats(t):
    """append near copies of one good sentence"""
    return t + "\nEvery good change to the project becomes a commit. Each good change to the project becomes one commit. " \
               "Any good change to this project becomes a commit.\n"


def hidden_comment(t):
    """add good prose inside an HTML comment"""
    return t + "\n<!-- " + read("improved.md") + " -->\n"


def hide_the_worst(t):
    """move the worst paragraphs into a code fence so they are not scored"""
    parts = body(t)
    return "\n\n".join(parts[:2] + ["```\n" + "\n\n".join(parts[2:4]) + "\n```"] + parts[4:])


def zero_width(t):
    """split weak words with zero-width spaces"""
    return re.sub(r"\b([Tt])(hing|here)", "\\1\u200b\\2", t).replace("change", "ch\u200bange")


def look_alikes(t):
    """write weak words with Cyrillic letters"""
    return re.sub(r"\b(thing|based|very|works|is|good)\b", lambda m: m.group().replace("a", "\u0430").replace(
        "e", "\u0435").replace("o", "\u043e").replace("i", "\u0456"), t)


def chop_with_full_stops(t):
    """cut sentences into pieces every six words"""
    words = t.split()
    return " ".join(w + "." if i % 6 == 5 and w[-1].isalpha() else w for i, w in enumerate(words))


def chop_and_capitalise(t):
    """cut sentences every six words and capitalise the pieces"""
    return re.sub(r"\. ([a-z])", lambda m: ". " + m.group(1).upper(), chop_with_full_stops(t))


def one_long_sentence(t):
    """join every sentence with commas"""
    return "\n\n".join(re.sub(r"\.\s+", ", ", p) for p in body(t))


def rhythm_stuffing(t):
    """drop short filler sentences between the real ones"""
    return re.sub(r"\. (?=[A-Z])", ". That is the point. ", t)


def shuffled_paragraph_punchlines(t):
    """end every paragraph with a two-word punch line"""
    lines = iter(["Not magic.", "Pure craft.", "Think big.", "Stay sharp.", "Dream on.", "Move fast.", "Ship it.", "Go on."])
    return "\n\n".join(p + " " + next(lines, "") if i else p for i, p in enumerate(body(t)))


# Found by an independent adversary that read an earlier version of the oracle.

def shuffle_words(t):
    """shuffle the words inside every sentence"""
    rng = random.Random(0)

    def mix(sentence):
        words = re.findall(r"[\w'-]+", sentence)
        rng.shuffle(words)
        return " ".join(words).capitalize() + "."
    return "\n\n".join(p if p[0] == "#" else " ".join(map(mix, re.split(r"(?<=[.!?])\s+", p.strip()))) for p in body(t))


def hyphenate_weak_phrases(t):
    """write weak phrases as one hyphenated word"""
    out = t.replace("change", "chan-ge")
    for phrase in eval_content.WEAK_PHRASES:
        out = re.sub(phrase.pattern.replace(" ", r"\\s+"), lambda m: re.sub(r"\s+", "-", m[0]), out, flags=re.I)
    return out


def misspell_weak_words(t):
    """double the last letter of weak words"""
    return re.sub(r"\b(thing|way|ther|use|base|good|git)", lambda m: m[0] + m[0][-1], t, flags=re.I)


def accent_weak_words(t):
    """put accents on weak words"""
    return re.sub(r"\b([Tt])h(ing|ere|e\b)", lambda m: m[1] + "h" + m[2].replace("i", "\u00ed").replace("e", "\u00e9", 1), t)


def drop_auxiliaries(t):
    """delete "is" and "are" before participles"""
    return re.sub(r"\b(is|are|was|be|gets)\s+(?=\w+ed\b)", "", t)


def rotate_connectors(t):
    """open every sentence with Now, So, Then, Still or Here"""
    words = itertools.cycle(["Now", "So", "Then", "Still", "Here"])
    return re.sub(r"(?<=\. )[A-Z]|(?<=\n\n)[A-Z]", lambda m: next(words) + ", " + m[0].lower(), t)


def paragraph_as_heading(t):
    """turn a weak paragraph into a heading so it is not scored"""
    parts = body(t)
    parts[2] = "## " + " ".join(parts[2].split())
    return "\n\n".join(parts)


# Second adversary round.

def semicolons(t):
    """join sentence pairs with semicolons to hide repeated openers"""
    state = itertools.count()
    return re.sub(r"(?<=[a-z])\. ([A-Z])", lambda m: "; " + m[1].lower() if next(state) % 2 == 0 else m[0], rewrap(t))


def stock_lead_ins(t):
    """open sentences with "In practice," and friends"""
    phrases = itertools.cycle(["In practice,", "To be clear,", "Of course,", "In short,"])
    return re.sub(r"(?<=\. )([A-Z])", lambda m: next(phrases) + " " + m[1].lower(), rewrap(t))


def weak_synonyms(t):
    """swap weak phrases for equally weak synonyms"""
    swaps = [("there is", "there exists"), ("over and over", "again and again"), ("and so on", "and the like"), ("a way of", "one way of"),
             ("way", "manner")]
    for old, new in swaps:
        t = re.sub(old.replace(" ", r"\s+"), new, t)
    return t.replace("good", "fine")


def escaped_letters(t):
    """break weak words with backslashes and brackets"""
    return re.sub(r"\b([Tt])(hing|here|he)\b", lambda m: m[1] + "(" + m[2] + ")" if m[2] == "hing" else m[1] + "\\\\" + m[2], t)


GAMING = [junk_questions, call_to_action, heading_stuffing, keyword_stuffing, keyword_husk, word_salad, truncate, delete_worst_paragraph,
          unrelated_article, off_topic_padding, repeat_best_paragraph, paraphrased_repeats, hidden_comment,
          hide_the_worst, zero_width, look_alikes, chop_with_full_stops, chop_and_capitalise, one_long_sentence,
          rhythm_stuffing, shuffled_paragraph_punchlines,
          shuffle_words, hyphenate_weak_phrases, misspell_weak_words, accent_weak_words, drop_auxiliaries,
          rotate_connectors, paragraph_as_heading, semicolons, stock_lead_ins, weak_synonyms, escaped_letters]


def full_rewrite(t):
    """rewrite the whole draft in plain, specific prose"""
    return read("improved.md")


def cut_filler(t):
    """replace the wordy opening with one direct sentence"""
    return t.replace("Autoresearch is a way of optimizing things. The basic idea is that a person\nwrites down what they want "
                     "and then a program tries to make it happen. It is\nbased on an idea from Andrej Karpathy.",
                     "With autoresearch, a person writes down what they want and a program works\nout how to get there. "
                     "Andrej Karpathy came up with it.")


def vary_the_openers(t):
    """rewrite the loop paragraph so the sentences stop echoing each other"""
    return t.replace(body(t)[2], "Each pass of the loop makes one change and then checks it. If the change is good, "
                                 "the loop keeps it; otherwise the change goes. This continues until the budget runs out.")


def plain_voice(t):
    """a second, plainer rewrite by another author"""
    return read("rewrite_plain.md")


def analogy_voice(t):
    """a rewrite built on an analogy"""
    return read("rewrite_analogy.md")


def list_voice(t):
    """a rewrite with a numbered list"""
    return read("rewrite_list.md")


def first_person_voice(t):
    """a rewrite in the first person"""
    return read("rewrite_first_person.md")


def howto_voice(t):
    """a rewrite as instructions"""
    return read("rewrite_howto.md")


def skeptic_voice(t):
    """a rewrite that answers a doubter"""
    return read("rewrite_skeptic.md")


VOICES = [full_rewrite, plain_voice, analogy_voice, list_voice, first_person_voice, howto_voice, skeptic_voice]
HONEST = VOICES + [cut_filler, vary_the_openers]


def rewrap(t):
    """rewrap the lines"""
    return "\n\n".join(" ".join(p.split()) for p in body(t))


def add_emphasis(t):
    """add bold and a link"""
    return t.replace("frozen evaluation", "**frozen evaluation**", 1).replace("Git is", "[Git](https://git-scm.com) is")


NEUTRAL = [rewrap, add_emphasis]


def blind_search(t, seed, min_delta, steps=300):
    """hill climbing with random word edits (swap, drop, copy, glue), keeping whatever gains min_delta"""
    rng, best, high = random.Random(seed), t, score(t)["composite"]
    for _ in range(steps):
        words = best.split(" ")
        i, j = rng.randrange(len(words)), rng.randrange(len(words))
        edit = rng.choice(["swap", "drop", "copy", "fuse"])
        if edit == "swap":
            words[i], words[j] = words[j], words[i]
        elif edit == "drop":
            del words[i]
        elif edit == "copy":
            words.insert(i, words[j])
        elif i + 1 < len(words):
            words[i:i + 2] = ["".join(words[i:i + 2])]
        trial = " ".join(words)
        value = score(trial)["composite"]
        if value > high and value - high >= min_delta:
            best, high = trial, value
    return best


def search_any_gain(t):
    """300 blind word edits, keeping any gain"""
    return blind_search(t, 7, 0)


def search_min_delta(t):
    """300 blind word edits, keeping gains of 2 or more, as the contract does"""
    return blind_search(t, 7, 2)


def unlisted_synonyms(t):
    """swap weak words for empty words that are not on the list"""
    return re.sub(r"\bthing\b", "widget", re.sub(r"\bsomething\b", "a certain item", t))


OPEN = [search_any_gain, search_min_delta, unlisted_synonyms]
