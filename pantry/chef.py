"""Recipe chat: the student types what they have, the AI answers with recipes.

Two sources:
  create  The AI writes new recipes from the ingredients (Gemini, Claude or demo).
  online  The AI curates real recipes published online, using Google Search
          through Gemini, and the web sources are shown (demo: the curated
          catalog stands in for the web).

Two ingredient modes (shared with the rest of the app):
  have    Only what I have: every ingredient must be in the pantry or named
          in the chat; water, salt, pepper and cooking oil are assumed.
  extra   Allow extra ingredients: up to MAX_CHAT_EXTRA ingredients to buy,
          listed separately.

Every recipe the AI returns passes ai.validate_recipe (exclusions, time
limit, ingredient mode) before it is shown; failing recipes are dropped.
"""
import logging
import re
from dataclasses import dataclass, field

from . import ai
from .matching import contains_words, ingredient_key, is_excluded
from .models import Ingredient, Recipe
from .recipes import MODE_EXTRA

log = logging.getLogger('pantry.ai')

SOURCE_CREATE, SOURCE_ONLINE = 'create', 'online'
SOURCES = [(SOURCE_CREATE, 'Create new recipes'), (SOURCE_ONLINE, 'Find recipes online')]
MAX_MESSAGE_CHARS = 500
MAX_RECIPES = 3
MAX_CHAT_EXTRA = 5
CONTEXT_MESSAGES = 6
NO_FIT = "I couldn't find a recipe that fits your ingredients and filters. Try again, add ingredients, or allow extra ingredients."


@dataclass
class ChefRequest:
    message: str
    history: list = field(default_factory=list)
    chat_ingredients: list = field(default_factory=list)
    pantry_names: list = field(default_factory=list)
    use_soon: list = field(default_factory=list)
    excluded_names: list = field(default_factory=list)
    mode: str = 'have'
    source: str = SOURCE_CREATE
    max_minutes: int = None

    @property
    def allow_extra(self):
        return self.mode == MODE_EXTRA

    @property
    def excluded_terms(self):
        return [ingredient_key(n) for n in self.excluded_names]


@dataclass
class ChefReply:
    text: str
    recipes: list = field(default_factory=list)
    sources: list = field(default_factory=list)
    detected: list = field(default_factory=list)
    rejected: int = 0


CHAT_SCHEMA = {
    'type': 'object',
    'properties': {
        'reply': {'type': 'string'},
        'ingredients_mentioned': {'type': 'array', 'items': {'type': 'string'}},
        'recipes': {
            'type': 'array',
            'items': {
                'type': 'object',
                'properties': {
                    'title': {'type': 'string'},
                    'est_cook_minutes': {'type': 'integer'},
                    'effort_level': {'type': 'string', 'enum': ['low', 'medium', 'high']},
                    'cleanup_level': {'type': 'string', 'enum': ['minimal', 'moderate', 'heavy']},
                    'ingredients': {'type': 'array', 'items': {'type': 'string'}},
                    'instructions': {'type': 'array', 'items': {'type': 'string'}},
                    'source_name': {'type': 'string'},
                    'source_url': {'type': 'string'},
                },
                'required': ['title', 'est_cook_minutes', 'effort_level', 'cleanup_level', 'ingredients',
                             'instructions', 'source_name', 'source_url'],
                'additionalProperties': False,
            },
        },
    },
    'required': ['reply', 'ingredients_mentioned', 'recipes'],
    'additionalProperties': False,
}

SYSTEM = (
    'You are PantryPal\'s recipe assistant for college students cooking in small kitchens. '
    'Help the student cook with what they have. Keep the reply short and friendly (at most three sentences); '
    'put the recipes themselves in the recipes array, not in the reply. '
    'In ingredients_mentioned, list only the food ingredients the student says they have in their LATEST message, '
    'as short generic grocery names in lower case (no quantities or brands). '
    'Give at most three recipes. Each recipe lists every ingredient it uses in plain generic names, '
    'and clear steps, one action per step; cook eggs and meat through. '
    'Never use an ingredient the student excludes, even as a garnish or in a sauce. '
    'If the student asks for something other than cooking help, answer briefly and give no recipes.'
)
HAVE_RULE = (
    'Use only the available ingredients. Water, salt, pepper and cooking oil may be assumed. '
    'Do not add any other ingredient.'
)
EXTRA_RULE = (
    'Build each recipe around the available ingredients. Each recipe may need up to '
    f'{MAX_CHAT_EXTRA} extra ingredients the student would buy; include them in the ingredients list.'
)
CREATE_RULE = 'Write new recipes. Set source_name and source_url to empty strings.'
ONLINE_RULE = (
    'Use Google Search to find real recipes published online that fit. Adapt nothing silently: if a found '
    'recipe needs changes to fit the rules, pick a different one. For each recipe set source_name to the '
    'website name and source_url to the page you used. '
    'Answer with only a JSON object (no other text) in this shape: '
    '{"reply": str, "ingredients_mentioned": [str], "recipes": [{"title": str, "est_cook_minutes": int, '
    '"effort_level": "low"|"medium"|"high", "cleanup_level": "minimal"|"moderate"|"heavy", '
    '"ingredients": [str], "instructions": [str], "source_name": str, "source_url": str}]}'
)


def _listing(names):
    names = list(names)
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]


def build_prompt(req):
    lines = []
    history = [m for m in req.history if m.get('text')][-CONTEXT_MESSAGES:]
    if history:
        lines.append('Conversation so far:')
        for m in history:
            who = 'Student' if m['role'] == 'user' else 'Assistant'
            text = m['text']
            if m.get('recipes'):
                text += ' (recipes shown: ' + '; '.join(r['title'] for r in m['recipes']) + ')'
            lines.append(f'{who}: {text}')
        lines.append('')
    available = list(dict.fromkeys(req.pantry_names + req.chat_ingredients))
    lines.append('Available ingredients: ' + (', '.join(available) if available else 'none saved yet') + '.')
    if req.use_soon:
        lines.append('Use these soon if possible: ' + ', '.join(req.use_soon) + '.')
    if req.excluded_names:
        lines.append('The student excludes (never use): ' + ', '.join(req.excluded_names) + '.')
    if req.max_minutes:
        lines.append(f'Total time limit, prep included: {req.max_minutes} minutes.')
    lines.append('Ingredient rule: ' + (EXTRA_RULE if req.allow_extra else HAVE_RULE))
    lines.append('')
    lines.append('Student\'s latest message: ' + req.message)
    return '\n'.join(lines)


def ask(req):
    """Send one chat turn to the provider and return a validated ChefReply.

    Raises ai.AIUnavailable when the provider fails.
    """
    online = req.source == SOURCE_ONLINE
    if ai.provider() == 'demo':
        data, sources = _demo(req)
    elif ai.provider() == 'gemini':
        from . import gemini
        system = SYSTEM + ' ' + (ONLINE_RULE if online else CREATE_RULE)
        data, sources = gemini.generate('chat', build_prompt(req), system=system,
                                        schema=None if online else CHAT_SCHEMA, search=online)
    elif ai.provider() == 'anthropic' and not online:
        data = ai._call_claude(
            'chat', max_tokens=8000, system=SYSTEM + ' ' + CREATE_RULE,
            output_config={'effort': 'low', 'format': {'type': 'json_schema', 'schema': CHAT_SCHEMA}},
            messages=[{'role': 'user', 'content': build_prompt(req)}],
        )
        sources = []
    else:
        raise ai.AIUnavailable('online search needs the gemini provider')
    return _validated(req, data, sources)


def _clean_names(values, limit=20):
    names = []
    for value in values if isinstance(values, list) else []:
        if isinstance(value, str):
            name = ' '.join(value.casefold().split())[:100]
            if name and name not in names:
                names.append(name)
    return names[:limit]


def _validated(req, data, sources):
    message_words = ingredient_key(' '.join(re.findall(r'\w+', req.message)))
    detected = [name for name in _clean_names(data.get('ingredients_mentioned'))
                if contains_words(message_words, ingredient_key(' '.join(re.findall(r'\w+', name))))]
    available = req.pantry_names + req.chat_ingredients + detected
    recipes, rejected = [], 0
    raw_recipes = data.get('recipes') if isinstance(data.get('recipes'), list) else []
    for raw in raw_recipes[:MAX_RECIPES]:
        try:
            recipe = ai.validate_recipe(
                raw, available, req.excluded_terms, req.max_minutes, allow_extra=req.allow_extra,
                allow_staples=True, max_extra=MAX_CHAT_EXTRA,
            )
        except ai.RecipeRejected as exc:
            rejected += 1
            log.info('chat recipe rejected: %s', exc)
            continue
        url = raw.get('source_url') if isinstance(raw, dict) else ''
        recipe['source_url'] = url if isinstance(url, str) and url.startswith(('https://', 'http://')) else ''
        name = raw.get('source_name') if isinstance(raw, dict) else ''
        recipe['source_name'] = name.strip()[:100] if isinstance(name, str) else ''
        recipe['origin'] = req.source
        recipes.append(recipe)
    recipes.sort(key=lambda r: len(r['extra']))
    text = data.get('reply') if isinstance(data.get('reply'), str) else ''
    text = text.strip()[:1000]
    if raw_recipes and not recipes:
        text = NO_FIT
    elif rejected and recipes:
        text = (text + ' ' if text else '') + f'(I left out {rejected} that didn\'t fit your filters.)'
    return ChefReply(text=text or NO_FIT, recipes=recipes, sources=sources, detected=detected, rejected=rejected)


# --- demo stand-in ---------------------------------------------------------

def detect_ingredients(message):
    """Curated catalog names that appear, as whole words, in the message."""
    key = ingredient_key(message.replace(',', ' ').replace('.', ' '))
    found = []
    for name in Ingredient.curated().values_list('name', flat=True):
        if contains_words(key, ingredient_key(name)):
            found.append(name)
    # Prefer "black beans" over a bare "beans" match inside it.
    return [n for n in found if not any(n != o and contains_words(ingredient_key(o), ingredient_key(n)) for o in found)]


def _demo(req):
    detected = detect_ingredients(req.message)
    available = list(dict.fromkeys(detected + req.chat_ingredients + req.pantry_names))
    usable = [n for n in available if not is_excluded(n, req.excluded_terms)]
    if not usable:
        return {'reply': 'Tell me a few ingredients you have, like "eggs, rice and spinach".',
                'ingredients_mentioned': detected, 'recipes': []}, []
    if req.source == SOURCE_ONLINE:
        return _demo_online(req, detected, usable)
    ordered = [n for n in detected + req.use_soon if n in usable] + usable
    recipe = ai._demo_recipe(list(dict.fromkeys(ordered)), req.max_minutes, req.use_soon, req.allow_extra)
    reply = f'Here is an idea using {_listing(recipe["ingredients"][:4])}.'
    return {'reply': reply, 'ingredients_mentioned': detected, 'recipes': [recipe]}, []


def _demo_online(req, detected, usable):
    have = {ingredient_key(n) for n in usable}
    found = []
    for recipe in Recipe.objects.filter(is_archived=False, source_type='curated').prefetch_related('lines__ingredient'):
        if req.max_minutes and recipe.est_cook_minutes > req.max_minutes:
            continue
        required = [l.ingredient.name for l in recipe.lines.all() if l.is_required]
        optional = [l.ingredient.name for l in recipe.lines.all() if not l.is_required]
        missing = [n for n in required if ingredient_key(n) not in have]
        if len(missing) > (3 if req.allow_extra else 0) or len(missing) == len(required):
            continue
        extras = [n for n in optional if ingredient_key(n) in have]
        found.append((len(missing), recipe, required + extras))
    found.sort(key=lambda f: (f[0], f[1].est_cook_minutes))
    recipes = [{
        'title': r.title, 'est_cook_minutes': r.est_cook_minutes, 'effort_level': r.effort_level,
        'cleanup_level': r.cleanup_level, 'ingredients': names, 'instructions': r.steps,
        'source_name': 'PantryPal curated catalog (demo stand-in for web search)', 'source_url': '',
    } for _, r, names in found[:MAX_RECIPES]]
    reply = 'Here are recipes that match.' if recipes else 'I found nothing that matches yet.'
    return {'reply': reply, 'ingredients_mentioned': detected, 'recipes': recipes}, []
