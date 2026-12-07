"""Controlled-source (curated) recipe recommendations.

Everything here is derived per request, never stored (D3): missing
ingredients, the recommendation rank and the near-miss list.
"""
from dataclasses import dataclass, field

from .models import IngredientExclusion, Recipe

MAX_MATCHES = 5
MAX_NEAR_MISSES = 3


@dataclass
class Match:
    recipe: Recipe
    required: list = field(default_factory=list)
    optional_have: list = field(default_factory=list)
    optional_other: list = field(default_factory=list)
    skipped: list = field(default_factory=list)  # optional ingredients the user excludes
    uses_soon: list = field(default_factory=list)
    missing: list = field(default_factory=list)

    @property
    def rank(self):
        # Use up food that needs using first, then prefer fuller and quicker meals.
        return (-len(self.uses_soon), -len(self.optional_have), self.recipe.est_cook_minutes, self.recipe.title)


def excluded_ingredient_ids(user):
    return set(IngredientExclusion.objects.filter(user=user).values_list('ingredient_id', flat=True))


def recommend(items, excluded_ids, max_minutes=None, limit=MAX_MATCHES):
    """Return (matches, near_misses) of curated recipes for a pantry.

    A recipe is a match only when every required ingredient is in the pantry,
    none of its required ingredients is excluded, and it fits the time limit.
    Excluded optional ingredients are listed as skipped instead.
    A near miss lacks exactly one required ingredient.
    """
    pantry_ids = {item.ingredient_id for item in items}
    soon_ids = {item.ingredient_id for item in items if item.use_soon}
    recipes = Recipe.objects.filter(is_archived=False, source_type='curated').prefetch_related('lines__ingredient')
    if max_minutes is not None:
        recipes = recipes.filter(est_cook_minutes__lte=max_minutes)

    matches, near = [], []
    for recipe in recipes:
        lines = sorted(recipe.lines.all(), key=lambda line: line.ingredient.name)
        required = [line for line in lines if line.is_required]
        if not required or any(line.ingredient_id in excluded_ids for line in required):
            continue
        optional = [line for line in lines if not line.is_required]
        match = Match(
            recipe=recipe,
            required=[line.ingredient.name for line in required],
            optional_have=[l.ingredient.name for l in optional if l.ingredient_id in pantry_ids and l.ingredient_id not in excluded_ids],
            optional_other=[l.ingredient.name for l in optional if l.ingredient_id not in pantry_ids and l.ingredient_id not in excluded_ids],
            skipped=[l.ingredient.name for l in optional if l.ingredient_id in excluded_ids],
            uses_soon=[l.ingredient.name for l in lines if l.ingredient_id in soon_ids and l.ingredient_id not in excluded_ids],
            missing=[line.ingredient.name for line in required if line.ingredient_id not in pantry_ids],
        )
        if not match.missing:
            matches.append(match)
        elif len(match.missing) == 1 and len(required) > 1:
            near.append(match)
    matches.sort(key=lambda m: m.rank)
    near.sort(key=lambda m: m.rank)
    return matches[:limit], near[:MAX_NEAR_MISSES]
