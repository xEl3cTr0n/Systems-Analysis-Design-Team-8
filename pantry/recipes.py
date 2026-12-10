"""Controlled-source (curated) recipe recommendations.

Everything here is derived per request, never stored (D3): missing
ingredients and the recommendation rank.

Two ingredient modes:
  have   Only what I have: every required ingredient is in the pantry.
  extra  Allow extra ingredients: also recipes that need up to
         MAX_EXTRA required ingredients you don't have yet.
"""
from dataclasses import dataclass, field

from .matching import contains_words, ingredient_key
from .models import Ingredient, IngredientExclusion, Recipe

MODE_HAVE, MODE_EXTRA = 'have', 'extra'
MODES = [(MODE_HAVE, 'Only what I have'), (MODE_EXTRA, 'Allow extra ingredients')]
MAX_MATCHES = {MODE_HAVE: 5, MODE_EXTRA: 8}
MAX_EXTRA = 3


def cooking_guidance(recipe):
    """Return a compact, practical cooking cue for the recipe card."""
    title = recipe.title.casefold()
    if 'omelet' in title:
        return {'action': 'Lift and fold', 'utensil': 'Rubber spatula',
                'cue': 'Use the flexible edge to lift the set egg and fold it over once.', 'visual': 'fold'}
    if 'fried rice' in title or 'stir-fry' in title:
        return {'action': 'Toss and stir', 'utensil': 'Wok spatula or wooden spoon',
                'cue': 'Keep the ingredients moving so the pan stays hot and nothing sticks.', 'visual': 'stir'}
    if 'quesadilla' in title or 'melt' in title or 'toast' in title:
        return {'action': 'Press and flip', 'utensil': 'Wide spatula',
                'cue': 'Slide underneath, flip once, and press gently until the filling is hot.', 'visual': 'fold'}
    if 'oats' in title or 'curry' in title or 'pasta' in title:
        return {'action': 'Stir gently', 'utensil': 'Wooden spoon',
                'cue': 'Scrape the bottom in slow circles so the sauce stays smooth and even.', 'visual': 'stir'}
    if 'potatoes' in title:
        return {'action': 'Turn and scrape', 'utensil': 'Wooden spatula',
                'cue': 'Turn the pieces now and then, scraping up the browned bits from the pan.', 'visual': 'stir'}
    return {'action': 'Stir gently', 'utensil': 'Wooden spoon',
            'cue': 'Stir from the bottom in wide circles until everything is warmed through.', 'visual': 'stir'}


def parse_mode(raw):
    return MODE_EXTRA if raw == MODE_EXTRA else MODE_HAVE


@dataclass
class Match:
    recipe: Recipe
    required: list = field(default_factory=list)
    optional_have: list = field(default_factory=list)
    optional_other: list = field(default_factory=list)
    skipped: list = field(default_factory=list)  # optional ingredients the user excludes
    uses_soon: list = field(default_factory=list)
    missing: list = field(default_factory=list)  # required ingredients to buy
    cooking: dict = field(default_factory=dict)

    @property
    def have_count(self):
        return len(self.required) - len(self.missing)

    @property
    def have_percent(self):
        return round(100 * self.have_count / len(self.required)) if self.required else 0

    @property
    def rank(self):
        # Fewest extras first, then use up food that needs using, then fuller and quicker meals.
        return (len(self.missing), -len(self.uses_soon), -len(self.optional_have),
                self.recipe.est_cook_minutes, self.recipe.title)


def exclusion_terms(user):
    """The user's exclusions as matching keys (whole-word matching)."""
    names = IngredientExclusion.objects.filter(user=user).values_list('ingredient__name', flat=True)
    return [ingredient_key(n) for n in names]


def blocked_ingredient_ids(terms):
    """Catalog ingredients any exclusion term blocks by whole words.

    Excluding "egg" blocks "eggs" but not "eggplant"; excluding "bean"
    blocks "black beans".
    """
    if not terms:
        return set()
    return {
        ingredient_id for ingredient_id, name in Ingredient.objects.values_list('id', 'name')
        if any(contains_words(ingredient_key(name), t) for t in terms)
    }


def excluded_ingredient_ids(user):
    return blocked_ingredient_ids(exclusion_terms(user))


def recommend(items, excluded_ids, max_minutes=None, mode=MODE_HAVE, limit=None):
    """Return curated recipe matches for a pantry, best first.

    A recipe qualifies when none of its required ingredients is excluded, it
    fits the time limit, and it is missing no required ingredient ("have"
    mode) or at most MAX_EXTRA of them ("extra" mode). Excluded optional
    ingredients are listed as skipped instead.
    """
    limit = limit or MAX_MATCHES[mode]
    allowed_missing = MAX_EXTRA if mode == MODE_EXTRA else 0
    pantry_keys = {ingredient_key(item.ingredient.name) for item in items}
    soon_keys = {ingredient_key(item.ingredient.name) for item in items if item.use_soon}
    recipes = Recipe.objects.filter(is_archived=False, source_type='curated').prefetch_related('lines__ingredient')
    if max_minutes is not None:
        recipes = recipes.filter(est_cook_minutes__lte=max_minutes)

    matches = []
    for recipe in recipes:
        lines = sorted(recipe.lines.all(), key=lambda line: line.ingredient.name)
        required = [line for line in lines if line.is_required]
        if not required or any(line.ingredient_id in excluded_ids for line in required):
            continue
        optional = [line for line in lines if not line.is_required]
        missing = [line.ingredient.name for line in required if ingredient_key(line.ingredient.name) not in pantry_keys]
        if len(missing) > allowed_missing or len(missing) == len(required):
            continue
        matches.append(Match(
            recipe=recipe,
            required=[line.ingredient.name for line in required],
            optional_have=[l.ingredient.name for l in optional if ingredient_key(l.ingredient.name) in pantry_keys and l.ingredient_id not in excluded_ids],
            optional_other=[l.ingredient.name for l in optional if ingredient_key(l.ingredient.name) not in pantry_keys and l.ingredient_id not in excluded_ids],
            skipped=[l.ingredient.name for l in optional if l.ingredient_id in excluded_ids],
            uses_soon=[l.ingredient.name for l in lines if ingredient_key(l.ingredient.name) in soon_keys and l.ingredient_id not in excluded_ids],
            missing=missing,
            cooking=cooking_guidance(recipe),
        ))
    matches.sort(key=lambda m: m.rank)
    return matches[:limit]
