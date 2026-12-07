"""Ingredient-name matching (ported from Milan's milan.py branch).

* Names compare by a key: lower case, single spaces, each word made roughly
  singular, so "Eggs", " egg " and "EGG" are the same ingredient and
  "tomatos" matches "tomatoes".
* Exclusions match whole words: excluding "egg" blocks "eggs" but not
  "eggplant"; excluding "bean" blocks "black beans".
* Likely typos get a "Did you mean ...?" suggestion from the catalog.
"""
import difflib


def normalize(value):
    """Lowercase and collapse every run of spaces to a single space."""
    return ' '.join((value or '').casefold().split())


def singular(word):
    """Rough English singular so 'eggs' and 'egg' compare as the same word."""
    if len(word) > 4 and word.endswith('ies'):
        return word[:-3] + 'y'
    if len(word) > 4 and word.endswith(('oes', 'ches', 'shes', 'xes')):
        return word[:-2]
    if len(word) > 3 and word.endswith('s') and not word.endswith('ss'):
        return word[:-1]
    return word


def ingredient_key(name):
    """Comparison key: normalized, split into words, each word singular."""
    return tuple(singular(w) for w in normalize(name).split())


def contains_words(name_key, term_key):
    """True when term_key appears as whole, consecutive words in name_key."""
    n = len(term_key)
    if not n:
        return False
    return any(name_key[i:i + n] == term_key for i in range(len(name_key) - n + 1))


def is_excluded(name, term_keys):
    """True when any exclusion term matches the ingredient name by whole words."""
    key = ingredient_key(name)
    return any(contains_words(key, term) for term in term_keys)


def suggest(name, known_names, cutoff=0.75):
    """Closest known name for a likely misspelling, else None.

    No suggestion is made when the name already matches a known name by key.
    """
    if not normalize(name):
        return None
    key = ingredient_key(name)
    known = list(known_names)
    if any(ingredient_key(k) == key for k in known):
        return None
    close = difflib.get_close_matches(normalize(name), known, n=1, cutoff=cutoff)
    return close[0] if close else None


# Basics the recipe chat assumes every kitchen has, even in "only what I have".
STAPLES = ('water', 'salt', 'pepper', 'black pepper', 'cooking oil', 'oil', 'vegetable oil')
STAPLE_KEYS = {ingredient_key(s) for s in STAPLES}


def is_staple(name):
    return ingredient_key(name) in STAPLE_KEYS
