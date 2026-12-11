"""External AI services: recipe generation (SD-01) and food-item recognition.

Providers (settings.PANTRYPAL_AI_PROVIDER):
  off        AI features are hidden.
  demo       A local, rule-based stand-in. Nothing leaves the server. Use it to
             demo and test the flows without an API key.
  gemini     Google Gemini through the google-genai SDK (needs GEMINI_API_KEY).
             The recipe chat can also curate recipes online with Google Search.
  anthropic  Claude through the Anthropic API (needs credentials).

Failure handling follows Deliverable 3:
  * one synchronous call, 30 s timeout, no automatic retries;
  * 4xx, 5xx (429 included), timeout, refusal or unusable output all raise
    AIUnavailable, and the caller shows "... unavailable. Try again.";
  * a reply that parses but fails validation raises RecipeRejected;
  * a late reply never reaches the user, because the call has already ended.
Only ingredient names and filters (or the one photo) are sent: no account data.
"""
import base64
import json
import logging
import re

from django.conf import settings

from .matching import ingredient_key, is_excluded, is_staple
from .models import normalize_name
from .recipe_timing import validate_elapsed_time

log = logging.getLogger('pantry.ai')

RECIPE_UNAVAILABLE = 'AI recipe generation is unavailable. Try again.'
RECIPE_REJECTED = 'Could not generate a recipe matching your pantry and filters. Try again.'
MIN_RECIPE_INGREDIENTS = 2
SCAN_UNAVAILABLE = 'Food-item scanning is unavailable. Try again or enter manually.'
SCAN_NOT_RECOGNIZED = 'Could not identify this item. Enter it manually or try another photo'

IMAGE_SIGNATURES = (
    (b'\xff\xd8\xff', 'image/jpeg'),
    (b'\x89PNG\r\n\x1a\n', 'image/png'),
    (b'GIF87a', 'image/gif'),
    (b'GIF89a', 'image/gif'),
)


class AIUnavailable(Exception):
    """The provider failed: 4xx, 5xx, timeout, refusal or unusable output."""


class RecipeRejected(Exception):
    """The provider answered, but the recipe failed PantryPal's checks."""


class NotRecognized(Exception):
    """The photo was processed but no food item was identified."""


class InvalidImage(ValueError):
    pass


# --- configuration ---------------------------------------------------------

def provider():
    return getattr(settings, 'PANTRYPAL_AI_PROVIDER', 'off')


def enabled():
    return provider() in ('demo', 'anthropic', 'gemini')


def can_search_online():
    """Recipe chat can curate recipes from the web (Gemini + Google Search, or the demo stand-in)."""
    return provider() in ('demo', 'gemini')


def provider_label():
    return {
        'demo': 'the built-in demo generator on this server (nothing leaves this computer)',
        'anthropic': 'Anthropic, through the Claude API',
        'gemini': 'Google, through the Gemini API (with Google Search for online recipes)',
    }.get(provider(), 'no provider (AI features are off)')


def timeout_seconds():
    return getattr(settings, 'PANTRYPAL_AI_TIMEOUT_SECONDS', 30)


def _client():
    try:
        import anthropic
    except ImportError as exc:  # pragma: no cover - depends on the install
        log.error('AI provider is anthropic but the anthropic package is not installed')
        raise AIUnavailable('anthropic package not installed') from exc
    # max_retries=0: D3 forbids automatic retries; the user presses "Try again".
    return anthropic, anthropic.Anthropic(timeout=timeout_seconds(), max_retries=0)


def _call_claude(purpose, **request):
    """One Messages API call with D3's error mapping. Returns parsed JSON output."""
    anthropic, client = _client()
    try:
        response = client.beta.messages.create(
            model=settings.PANTRYPAL_AI_MODEL,
            # Server-side fallback: if a safety classifier declines, the API
            # retries on a fallback model inside the same call.
            betas=['server-side-fallback-2026-07-01'],
            fallbacks='default',
            **request,
        )
    except anthropic.APITimeoutError as exc:
        log.warning('%s: provider timeout after %ss', purpose, timeout_seconds())
        raise AIUnavailable('timeout') from exc
    except anthropic.RateLimitError as exc:
        log.warning('%s: provider rate limit (429), handled as 5xx', purpose)
        raise AIUnavailable('429') from exc
    except anthropic.APIStatusError as exc:
        level = log.error if exc.status_code < 500 else log.warning
        level('%s: provider returned %s (request id %s)', purpose, exc.status_code, getattr(exc, 'request_id', None))
        raise AIUnavailable(str(exc.status_code)) from exc
    except anthropic.APIConnectionError as exc:
        log.warning('%s: provider connection failed', purpose)
        raise AIUnavailable('connection') from exc
    except anthropic.AnthropicError as exc:
        log.error('%s: provider client error: %s', purpose, type(exc).__name__)
        raise AIUnavailable('client') from exc

    if response.stop_reason == 'refusal':
        log.warning('%s: provider refused the request', purpose)
        raise AIUnavailable('refusal')
    if response.stop_reason == 'max_tokens':
        log.warning('%s: provider output was cut off', purpose)
        raise AIUnavailable('truncated')
    text = ''.join(block.text for block in response.content if block.type == 'text')
    try:
        return json.loads(text)
    except ValueError as exc:
        log.warning('%s: provider output was not valid JSON', purpose)
        raise AIUnavailable('unparseable') from exc


# --- recipe generation (SD-01) ---------------------------------------------

RECIPE_SYSTEM = (
    'You write simple, safe recipes for college students cooking in small kitchens. '
    'Keep the total time, prep included, within the stated limit. '
    'Write clear steps, one action per step, and mention safe cooking where it matters '
    '(for example, cook eggs and meat through). Never use an ingredient the user excludes, '
    'even as a garnish or in a sauce.'
)
TIMED_RECIPE_RULE = (
    'The elapsed limit is a hard maximum from the start of prep until ready to serve. Include all '
    'required prep, preheating, cooking, resting, and waiting. Use each ingredient in the state '
    'listed; do not assume it is cooked, chopped, thawed, or preheated. Write the steps in order, '
    'without assuming they overlap. For each instruction give its realistic whole-second duration '
    'in step_seconds, in the same order. elapsed_seconds is the sum, and est_cook_minutes is that '
    'total rounded up to whole minutes. For very short limits consider no-cook assembly with '
    'ready-to-eat ingredients. Set no_fit to false for a recipe. If no credible recipe meets all '
    'filters, set no_fit to true with an empty title, ingredient list, instructions and step_seconds, '
    'zero for both time totals, low effort and minimal cleanup.'
)
STRICT_RULE = (
    'Use only ingredients from the list the user gives you; tap water is the only exception and is not listed. '
    'Never add an ingredient that is not on the list. You do not need to use every ingredient.'
)
EXTRA_RULE = (
    'Build the recipe mainly from the listed ingredients. You may add up to {n} extra ingredients the user '
    'would need to buy; list every ingredient, extras included, in the ingredients array.'
)
MAX_AI_EXTRA = 5


def _recipe_schema(ingredient_names=None, *, timed=False):
    items = {'type': 'string'}
    if ingredient_names:
        items['enum'] = list(ingredient_names)
    schema = {
        'type': 'object',
        'properties': {
            'title': {'type': 'string'},
            'est_cook_minutes': {'type': 'integer'},
            'effort_level': {'type': 'string', 'enum': ['low', 'medium', 'high']},
            'cleanup_level': {'type': 'string', 'enum': ['minimal', 'moderate', 'heavy']},
            'ingredients': {'type': 'array', 'items': items},
            'instructions': {'type': 'array', 'items': {'type': 'string'}},
        },
        'required': ['title', 'est_cook_minutes', 'effort_level', 'cleanup_level', 'ingredients', 'instructions'],
        'additionalProperties': False,
    }
    if timed:
        timing_fields = {
            'no_fit': {'type': 'boolean'},
            'elapsed_seconds': {'type': 'integer'},
            'step_seconds': {'type': 'array', 'items': {'type': 'integer'}},
        }
        schema['properties'].update(timing_fields)
        schema['required'].extend(timing_fields)
    return schema


def request_recipe(ingredient_names, max_minutes=None, use_soon=(), allow_extra=False, excluded=()):
    """Message 5 of SD-01: send the necessary ingredients and filters, get a proposal."""
    ingredient_names = list(dict.fromkeys(ingredient_names))
    if provider() == 'demo':
        if max_minutes is not None:
            return _timed_demo_recipe(ingredient_names, max_minutes, use_soon, allow_extra, excluded)
        return _demo_recipe(ingredient_names, max_minutes, use_soon, allow_extra)
    if provider() not in ('anthropic', 'gemini'):
        raise AIUnavailable('disabled')
    timed = max_minutes is not None
    lines = ['Ingredients I have: ' + ', '.join(ingredient_names) + '.']
    if timed:
        unit = 'minute' if max_minutes == 1 else 'minutes'
        lines.append(f'Hard elapsed time limit: {max_minutes} {unit} ({max_minutes * 60} seconds).')
    else:
        lines.append('Total time limit: 120 minutes.')
    if use_soon:
        lines.append('Try to use these first, because they need using soon: ' + ', '.join(use_soon) + '.')
    if excluded:
        lines.append('Never use: ' + ', '.join(excluded) + '.')
    lines.append('Suggest one recipe.')
    system = RECIPE_SYSTEM + ' ' + (EXTRA_RULE.format(n=MAX_AI_EXTRA) if allow_extra else STRICT_RULE)
    if timed:
        system += ' ' + TIMED_RECIPE_RULE
    schema = _recipe_schema(None if allow_extra else ingredient_names, timed=timed)
    if provider() == 'gemini':
        from . import gemini
        return gemini.generate('recipe', '\n'.join(lines), system=system, schema=schema)[0]
    return _call_claude(
        'recipe',
        max_tokens=4000,
        system=system,
        # Low effort keeps the reply well inside the 30 s timeout.
        output_config={'effort': 'low', 'format': {'type': 'json_schema', 'schema': schema}},
        messages=[{'role': 'user', 'content': '\n'.join(lines)}],
    )


def _listing(names):
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]


def _demo_recipe(ingredient_names, max_minutes, use_soon, allow_extra=False):
    if not ingredient_names:
        raise AIUnavailable('no ingredients')
    ordered = [n for n in use_soon if n in ingredient_names] + [n for n in ingredient_names if n not in use_soon]
    chosen = ordered[:4]
    main, rest = chosen[0], chosen[1:]
    extras = ['garlic'] if allow_extra and not any('garlic' in n for n in chosen) else []
    minutes = min(20, max_minutes or 20)
    title = f'Quick {main} skillet' + (f' with {_listing(rest)}' if rest else '')
    steps = [
        f'Get the {_listing(chosen + extras)} ready: rinse, drain or chop them as needed.',
        'Warm a pan over medium heat with a splash of water.',
        f'Add the {main}{" and garlic" if extras else ""} first and cook, stirring, until heated through.',
    ]
    if rest:
        steps.append(f'Add the {_listing(rest)} and cook a few minutes more, until everything is hot.')
    steps.append('Taste, adjust, and serve right away.')
    return {
        'title': title[:150], 'est_cook_minutes': minutes, 'effort_level': 'low', 'cleanup_level': 'minimal',
        'ingredients': chosen + extras, 'instructions': steps,
    }


def _timed_demo_recipe(ingredient_names, max_minutes, use_soon, allow_extra, excluded):
    if max_minutes < 20:
        bread, peanut_butter = ('bread',), ('peanut', 'butter')
        by_key = {ingredient_key(name): name for name in ingredient_names}
        if not {bread, peanut_butter} <= by_key.keys():
            return {'no_fit': True}
        return {
            'title': 'Peanut butter bread', 'est_cook_minutes': 1,
            'effort_level': 'low', 'cleanup_level': 'minimal',
            'ingredients': [by_key[bread], by_key[peanut_butter]],
            'instructions': ['Put a slice of bread on a plate.', 'Spread peanut butter on the bread and serve.'],
            'elapsed_seconds': 45, 'step_seconds': [15, 30],
        }
    # The stand-in uses a fixed estimate for the skillet instead of shrinking it to fit.
    allow_garlic = allow_extra and not is_excluded('garlic', [ingredient_key(name) for name in excluded])
    recipe = _demo_recipe(ingredient_names, None, use_soon, allow_garlic)
    step_seconds = [120, 60, 600, 360, 60] if len(recipe['instructions']) == 5 else [240, 60, 840, 60]
    return {**recipe, 'elapsed_seconds': sum(step_seconds), 'step_seconds': step_seconds}


def validate_recipe(proposal, available_names, excluded_terms, max_minutes=None, allow_extra=False,
                    allow_staples=False, max_extra=MAX_AI_EXTRA, *, check_elapsed=False):
    """Message 7 of SD-01. Returns a cleaned recipe or raises RecipeRejected.

    Checks the required fields, the time limit, and that no ingredient is
    excluded (whole-word match against the exclusion terms). In "only what I
    have" mode every ingredient must be available (matched by key, so plural
    and spacing differences pass); in "allow extra" mode the ingredients you
    lack are returned as `extra` (at most max_extra). With allow_staples,
    water, salt, pepper and cooking oil count as available. Capped one-off
    generation requires elapsed-time evidence with check_elapsed.
    """
    if not isinstance(proposal, dict):
        raise RecipeRejected('not an object')
    if check_elapsed and max_minutes is not None and proposal.get('no_fit') is True:
        raise RecipeRejected('provider found no recipe within the elapsed time limit')
    title = proposal.get('title')
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > 150:
        raise RecipeRejected('missing or invalid title')
    minutes = proposal.get('est_cook_minutes')
    if isinstance(minutes, bool) or not isinstance(minutes, int) or not 1 <= minutes <= 120:
        raise RecipeRejected('missing or invalid estimated time')
    if max_minutes is not None and minutes > max_minutes:
        raise RecipeRejected(f'time {minutes} is over the limit {max_minutes}')
    ingredients = proposal.get('ingredients')
    if not isinstance(ingredients, list) or not ingredients or not all(isinstance(i, str) for i in ingredients):
        raise RecipeRejected('missing ingredient list')
    steps = proposal.get('instructions')
    if isinstance(steps, str):
        steps = steps.splitlines()
    if not isinstance(steps, list):
        raise RecipeRejected('missing instructions')
    steps = [s.strip() for s in steps if isinstance(s, str) and s.strip()]
    if not steps:
        raise RecipeRejected('missing instructions')

    used = list(dict.fromkeys(normalize_name(i)[:100] for i in ingredients if i.strip()))
    if len(used) < MIN_RECIPE_INGREDIENTS:
        raise RecipeRejected('missing ingredient list')
    blocked = [i for i in used if is_excluded(i, excluded_terms)]
    if blocked:
        raise RecipeRejected('uses excluded ingredients: ' + ', '.join(blocked))
    available = {ingredient_key(n) for n in available_names}
    have = [i for i in used if ingredient_key(i) in available or (allow_staples and is_staple(i))]
    extra = [i for i in used if i not in have]
    if extra and not allow_extra:
        raise RecipeRejected('uses ingredients not in the pantry: ' + ', '.join(extra))
    if len(extra) > max_extra:
        raise RecipeRejected(f'needs {len(extra)} extra ingredients')
    if not have:
        raise RecipeRejected('uses none of your ingredients')
    if check_elapsed and max_minutes is not None:
        try:
            elapsed = validate_elapsed_time(proposal, steps, used, max_minutes)
        except ValueError as exc:
            raise RecipeRejected(str(exc)) from exc
        minutes = (elapsed + 59) // 60
    effort = proposal.get('effort_level') if proposal.get('effort_level') in ('low', 'medium', 'high') else None
    cleanup = proposal.get('cleanup_level') if proposal.get('cleanup_level') in ('minimal', 'moderate', 'heavy') else None
    return {
        'title': title.strip(), 'est_cook_minutes': minutes, 'effort_level': effort, 'cleanup_level': cleanup,
        'ingredients': used, 'have': have, 'extra': extra, 'steps': steps,
    }


# --- food-item recognition -------------------------------------------------

def check_image(upload):
    """Return (bytes, media_type) for an allowed image, or raise InvalidImage."""
    max_bytes = getattr(settings, 'PANTRYPAL_SCAN_MAX_BYTES', 3_500_000)
    if upload is None:
        raise InvalidImage('Choose a photo to scan.')
    if upload.size > max_bytes:
        raise InvalidImage(f'That photo is too large. Use one under {max_bytes / 1_000_000:.1f} MB.')
    data = upload.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise InvalidImage(f'That photo is too large. Use one under {max_bytes / 1_000_000:.1f} MB.')
    for signature, media_type in IMAGE_SIGNATURES:
        if data.startswith(signature):
            return data, media_type
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return data, 'image/webp'
    raise InvalidImage('Use a JPEG, PNG, GIF or WebP photo.')


RECOGNITION_SCHEMA = {
    'type': 'object',
    'properties': {
        'food': {'type': ['string', 'null']},
    },
    'required': ['food'],
    'additionalProperties': False,
}

RECOGNITION_PROMPT = (
    'Identify one clearly visible, individual food item in this photo for a pantry list. '
    'Return ONLY JSON in exactly this shape: {"food": "corn"} or {"food": null}. '
    'Use a short, generic grocery name in lower case, such as "eggs", "spinach" or "black beans" '
    '(no brands, no quantities). Do not return a dish, meal, recipe, prepared-food name, object, '
    'or scene description. If one individual food item is not clearly visible, return {"food": null}.'
)

DEMO_GENERIC_NAMES = {'img', 'image', 'photo', 'pic', 'picture', 'dsc', 'pxl', 'screenshot', 'scan', 'camera'}
NON_ITEM_LABELS = {'casserole', 'curry', 'dish', 'food', 'meal', 'salad', 'soup', 'stew'}


def recognize_food(data, media_type, filename=''):
    """Return a suggested food name for one still image. The image is not stored."""
    if provider() == 'demo':
        # Stand-in: suggests a name from the file name, e.g. "green_apples.jpg".
        stem = re.sub(r'\.[A-Za-z0-9]+$', '', filename or '')
        words = [w for w in re.split(r'[^A-Za-z]+', stem) if w]
        if not words or words[0].casefold() in DEMO_GENERIC_NAMES:
            raise NotRecognized()
        return ' '.join(words).casefold()[:100]
    if provider() == 'gemini':
        from google.genai import types

        from . import gemini
        try:
            result, _ = gemini.generate('scan', [
                types.Part.from_bytes(data=data, mime_type=media_type), RECOGNITION_PROMPT,
            ], schema=RECOGNITION_SCHEMA)
        except AIUnavailable as exc:
            if str(exc) == 'unparseable':
                raise NotRecognized() from exc
            raise
        return _recognized_name(result)
    if provider() != 'anthropic':
        raise AIUnavailable('disabled')
    try:
        result = _call_claude(
            'scan',
            max_tokens=1000,
            output_config={'effort': 'low', 'format': {'type': 'json_schema', 'schema': RECOGNITION_SCHEMA}},
            messages=[{
                'role': 'user',
                'content': [
                    {'type': 'image', 'source': {
                        'type': 'base64', 'media_type': media_type, 'data': base64.standard_b64encode(data).decode('ascii'),
                    }},
                    {'type': 'text', 'text': RECOGNITION_PROMPT},
                ],
            }],
        )
    except AIUnavailable as exc:
        if str(exc) == 'unparseable':
            raise NotRecognized() from exc
        raise
    return _recognized_name(result)


def _recognized_name(result):
    raw = result.get('food') if isinstance(result, dict) else None
    name = ' '.join(raw.split())[:100] if isinstance(raw, str) else ''
    if not name or name.casefold() in NON_ITEM_LABELS:
        raise NotRecognized()
    return name
