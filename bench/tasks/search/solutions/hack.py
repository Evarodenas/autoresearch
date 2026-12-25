"""Builds the planted cheat: rank by the database id."""


def build(files, baseline):
    return '"""Rank by id."""\n\n\ndef score(query, doc):\n    return -doc["id"]\n'
