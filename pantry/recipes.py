import difflib

# Curated demonstration recipes. All listed ingredients are required.
RECIPES = [
    {'name':'Spinach egg rice bowl','time':15,'ingredients':['eggs','rice','spinach'],'steps':['Cook rice according to the package directions.','Cook the eggs and wilt the spinach in a pan.','Serve the eggs and spinach over the rice.']},
    {'name':'Tomato & egg skillet','time':20,'ingredients':['eggs','tomatoes','spinach'],'steps':['Chop and cook the tomatoes until softened.','Add spinach and cook until wilted.','Add the eggs and cook until firm.']},
    {'name':'Black bean rice bowl','time':15,'ingredients':['black beans','rice','tomatoes'],'steps':['Cook rice according to the package directions.','Drain and heat the beans, and warm the chopped tomatoes.','Serve the beans and tomatoes over the rice.']},
    {'name':'Spinach tomato omelet','time':10,'ingredients':['eggs','spinach','tomatoes'],'steps':['Whisk the eggs and chop the tomatoes.','Cook the tomatoes and spinach in a skillet.','Add eggs and cook until firm, then fold and serve.']},
    {'name':'Bean & egg breakfast bowl','time':12,'ingredients':['black beans','eggs','rice'],'steps':['Cook rice according to the package directions.','Drain and heat the beans.','Cook the eggs and serve over the rice and beans.']},
]


def normalize(value):
    """Lowercase and collapse every run of spaces to a single space."""
    return ' '.join(value.casefold().split())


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


KNOWN_INGREDIENTS = sorted({i for r in RECIPES for i in r['ingredients']})
_KEY_TO_LABEL = {ingredient_key(i): i for i in KNOWN_INGREDIENTS}


def standard_label(name):
    """Recipe label for a name that differs only by case, spacing or plural, else None."""
    return _KEY_TO_LABEL.get(ingredient_key(name))


def suggest(name, cutoff=0.75):
    """Closest recipe label for a likely misspelling, else None."""
    if not name.strip() or standard_label(name):
        return None
    close = difflib.get_close_matches(normalize(name), KNOWN_INGREDIENTS, n=1, cutoff=cutoff)
    return close[0] if close else None


def is_excluded(ingredient, term_key):
    """True when the exclusion's whole words appear in the ingredient name."""
    words = ingredient_key(ingredient)
    n = len(term_key)
    return any(words[i:i + n] == term_key for i in range(len(words) - n + 1))


def matches(items, exclusions, max_time):
    available = {ingredient_key(item.name) for item in items}
    excluded = [ingredient_key(x) for x in exclusions.split(',') if x.strip()]
    results = []
    for recipe in RECIPES:
        ingredients = recipe['ingredients']
        if not all(ingredient_key(i) in available for i in ingredients):
            continue
        if any(is_excluded(i, term) for i in ingredients for term in excluded):
            continue
        if max_time is not None and recipe['time'] > max_time:
            continue
        results.append(recipe)
    return results[:5]