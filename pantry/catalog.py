"""Load the curated recipe catalog from pantry/data/curated_recipes.json.

The same function is used by the seed migration (with historical models) and
by `manage.py load_recipes` (with current models), so it receives the model
classes instead of importing them.
"""
import json
from pathlib import Path

CATALOG_PATH = Path(__file__).resolve().parent / 'data' / 'curated_recipes.json'


class CatalogError(ValueError):
    pass


def read_catalog(path=CATALOG_PATH):
    with open(path, encoding='utf-8') as handle:
        return json.load(handle)


def _norm(value):
    return ' '.join(value.split()).casefold()


def validate_catalog(data):
    """Reject recipes the data dictionary forbids before any row is written."""
    errors = []
    for index, entry in enumerate(data.get('recipes', [])):
        label = entry.get('title') or f'recipe #{index + 1}'
        if not str(entry.get('title', '')).strip():
            errors.append(f'{label}: title is required')
        if len(str(entry.get('title', ''))) > 150:
            errors.append(f'{label}: title is longer than 150 characters')
        minutes = entry.get('minutes')
        if not isinstance(minutes, int) or not 1 <= minutes <= 120:
            errors.append(f'{label}: minutes must be a whole number from 1 to 120')
        if not entry.get('required'):
            errors.append(f'{label}: a recipe needs at least one required ingredient')
        if not [s for s in entry.get('steps', []) if str(s).strip()]:
            errors.append(f'{label}: instructions are required')
        if entry.get('effort') not in (None, 'low', 'medium', 'high'):
            errors.append(f'{label}: effort must be low, medium or high')
        if entry.get('cleanup') not in (None, 'minimal', 'moderate', 'heavy'):
            errors.append(f'{label}: cleanup must be minimal, moderate or heavy')
        steps = entry.get('steps', [])
        guidance = entry.get('guidance')
        if guidance and (
            type(guidance.get('step')) is not int or not 1 <= guidance['step'] <= len(steps)
            or not all(guidance.get(field) for field in ('action', 'utensil', 'tip'))
            or guidance.get('visual') not in (None, 'stir', 'fold')
        ):
            errors.append(f'{label}: cooking guidance must name a valid step, action, utensil and tip')
        for number, options in entry.get('step_options', {}).items():
            if number not in {str(step) for step in range(1, len(steps) + 1)} or not options.get('text'):
                errors.append(f'{label}: cooking options must provide instructions for an existing step')
            if options.get('extras', {}).keys() - set(entry.get('optional', [])):
                errors.append(f'{label}: step extras must use listed optional ingredients')
        overlap = {_norm(n) for n in entry.get('required', [])} & {_norm(n) for n in entry.get('optional', [])}
        if overlap:
            errors.append(f'{label}: listed as both required and optional: {", ".join(sorted(overlap))}')
    if errors:
        raise CatalogError('; '.join(errors))


def load_catalog(Ingredient, Recipe, RecipeIngredient, data=None):
    """Create or update catalog ingredients and curated recipes. Idempotent.

    Recipes are matched by title. A curated recipe that is no longer in the
    file is archived, not deleted. Returns (created, updated, archived).
    """
    data = data if data is not None else read_catalog()
    validate_catalog(data)

    categories = {_norm(k): v for k, v in data.get('ingredients', {}).items()}
    cache = {}

    def ingredient(name):
        key = _norm(name)
        if key not in cache:
            obj, made = Ingredient.objects.get_or_create(name=key, defaults={'category': categories.get(key, '')})
            if not made and not obj.category and categories.get(key):
                obj.category = categories[key]
                obj.save(update_fields=['category'])
            cache[key] = obj
        return cache[key]

    for name in categories:
        ingredient(name)

    created = updated = 0
    titles = []
    for entry in data.get('recipes', []):
        title = entry['title'].strip()
        titles.append(title)
        values = {
            'est_cook_minutes': entry['minutes'],
            'effort_level': entry.get('effort'),
            'cleanup_level': entry.get('cleanup'),
            'instructions': '\n'.join(s.strip() for s in entry['steps'] if s.strip()),
            'source_type': 'curated',
            'is_archived': False,
        }
        recipe = Recipe.objects.filter(title=title, source_type='curated').first()
        if recipe:
            for field, value in values.items():
                setattr(recipe, field, value)
            recipe.save()
            RecipeIngredient.objects.filter(recipe=recipe).delete()
            updated += 1
        else:
            recipe = Recipe.objects.create(title=title, **values)
            created += 1
        lines = {}
        for name in entry.get('optional', []):
            lines[_norm(name)] = False
        for name in entry['required']:
            lines[_norm(name)] = True
        RecipeIngredient.objects.bulk_create(
            [RecipeIngredient(recipe=recipe, ingredient=ingredient(n), is_required=req) for n, req in lines.items()]
        )

    archived = (
        Recipe.objects.filter(source_type='curated', is_archived=False).exclude(title__in=titles).update(is_archived=True)
    )
    return created, updated, archived
