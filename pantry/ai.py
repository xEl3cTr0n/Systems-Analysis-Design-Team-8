"""External AI services: recipe generation (SD-01) and food-item recognition.

Providers (settings.PANTRYPAL_AI_PROVIDER):
  off        AI features are hidden.
  demo       A local, rule-based stand-in. Nothing leaves the server. Use it to
             demo and test the flows without an API key.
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

from .models import normalize_name

log = logging.getLogger('pantry.ai')

RECIPE_UNAVAILABLE = 'AI recipe generation is unavailable. Try again.'
RECIPE_REJECTED = 'Could not generate a recipe matching your pantry and filters. Try again.'
SCAN_UNAVAILABLE = 'Food-item scanning is unavailable. Try again or enter manually.'
SCAN_NOT_RECOGNIZED = "We couldn't recognize a food item in that photo. Try another photo or enter it manually."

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
    return provider() in ('demo', 'anthropic')


def provider_label():
    return {
        'demo': 'the built-in demo generator on this server (nothing leaves this computer)',
        'anthropic': 'Anthropic, through the Claude API',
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
    'Use only ingredients from the list the user gives you; tap water is the only exception and is not listed. '
    'Never add an ingredient that is not on the list. You do not need to use every ingredient. '
    'Keep the total time, prep included, within the stated limit. '
    'Write clear numbered-style steps, one action per step, and mention safe cooking where it matters '
    '(for example, cook eggs and meat through).'
)


def _recipe_schema(ingredient_names):
    return {
        'type': 'object',
        'properties': {
            'title': {'type': 'string'},
            'est_cook_minutes': {'type': 'integer'},
            'effort_level': {'type': 'string', 'enum': ['low', 'medium', 'high']},
            'cleanup_level': {'type': 'string', 'enum': ['minimal', 'moderate', 'heavy']},
            'ingredients': {'type': 'array', 'items': {'type': 'string', 'enum': list(ingredient_names)}},
            'instructions': {'type': 'array', 'items': {'type': 'string'}},
        },
        'required': ['title', 'est_cook_minutes', 'effort_level', 'cleanup_level', 'ingredients', 'instructions'],
        'additionalProperties': False,
    }


def request_recipe(ingredient_names, max_minutes=None, use_soon=()):
    """Message 5 of SD-01: send the necessary ingredients and filters, get a proposal."""
    ingredient_names = list(dict.fromkeys(ingredient_names))
    if provider() == 'demo':
        return _demo_recipe(ingredient_names, max_minutes, use_soon)
    if provider() != 'anthropic':
        raise AIUnavailable('disabled')
    limit = max_minutes or 120
    lines = [
        'Ingredients I have: ' + ', '.join(ingredient_names) + '.',
        f'Total time limit: {limit} minutes.',
    ]
    if use_soon:
        lines.append('Try to use these first, because they need using soon: ' + ', '.join(use_soon) + '.')
    lines.append('Suggest one recipe.')
    return _call_claude(
        'recipe',
        max_tokens=4000,
        system=RECIPE_SYSTEM,
        # Low effort keeps the reply well inside the 30 s timeout.
        output_config={'effort': 'low', 'format': {'type': 'json_schema', 'schema': _recipe_schema(ingredient_names)}},
        messages=[{'role': 'user', 'content': '\n'.join(lines)}],
    )


def _demo_recipe(ingredient_names, max_minutes, use_soon):
    if not ingredient_names:
        raise AIUnavailable('no ingredients')
    ordered = [n for n in use_soon if n in ingredient_names] + [n for n in ingredient_names if n not in use_soon]
    chosen = ordered[:4]
    minutes = min(20, max_minutes or 20)
    main, rest = chosen[0], chosen[1:]

    def listing(names):
        return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]

    title = f'Quick {main} skillet' + (f' with {listing(rest)}' if rest else '')
    steps = [
        f'Get the {listing(chosen)} ready: rinse, drain or chop them as needed.',
        'Warm a pan over medium heat with a splash of water.',
        f'Add the {main} first and cook, stirring, until heated through.',
    ]
    if rest:
        steps.append(f'Add the {listing(rest)} and cook a few minutes more, until everything is hot.')
    steps.append('Taste, adjust, and serve right away.')
    return {
        'title': title[:150], 'est_cook_minutes': minutes, 'effort_level': 'low', 'cleanup_level': 'minimal',
        'ingredients': chosen, 'instructions': steps,
    }


def validate_recipe(proposal, pantry_names, excluded_names, max_minutes=None):
    """Message 7 of SD-01. Returns a cleaned recipe or raises RecipeRejected.

    Checks the required fields, that every listed ingredient is in the saved
    pantry, that none is excluded, and the time limit.
    """
    if not isinstance(proposal, dict):
        raise RecipeRejected('not an object')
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

    pantry = {normalize_name(n) for n in pantry_names}
    excluded = {normalize_name(n) for n in excluded_names}
    used = list(dict.fromkeys(normalize_name(i) for i in ingredients if i.strip()))
    if not used:
        raise RecipeRejected('missing ingredient list')
    unavailable = [i for i in used if i not in pantry]
    if unavailable:
        raise RecipeRejected('uses ingredients not in the pantry: ' + ', '.join(unavailable))
    blocked = [i for i in used if i in excluded]
    if blocked:
        raise RecipeRejected('uses excluded ingredients: ' + ', '.join(blocked))
    effort = proposal.get('effort_level') if proposal.get('effort_level') in ('low', 'medium', 'high') else None
    cleanup = proposal.get('cleanup_level') if proposal.get('cleanup_level') in ('minimal', 'moderate', 'heavy') else None
    return {
        'title': title.strip(), 'est_cook_minutes': minutes, 'effort_level': effort, 'cleanup_level': cleanup,
        'ingredients': used, 'steps': steps,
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
        'recognized': {'type': 'boolean'},
        'food_name': {'type': 'string'},
    },
    'required': ['recognized', 'food_name'],
    'additionalProperties': False,
}

DEMO_GENERIC_NAMES = {'img', 'image', 'photo', 'pic', 'picture', 'dsc', 'pxl', 'screenshot', 'scan', 'camera'}


def recognize_food(data, media_type, filename=''):
    """Return a suggested food name for one still image. The image is not stored."""
    if provider() == 'demo':
        # Stand-in: suggests a name from the file name, e.g. "green_apples.jpg".
        stem = re.sub(r'\.[A-Za-z0-9]+$', '', filename or '')
        words = [w for w in re.split(r'[^A-Za-z]+', stem) if w]
        if not words or words[0].casefold() in DEMO_GENERIC_NAMES:
            raise NotRecognized()
        return ' '.join(words).casefold()[:100]
    if provider() != 'anthropic':
        raise AIUnavailable('disabled')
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
                {'type': 'text', 'text': (
                    'Identify the single main food item in this photo for a pantry list. '
                    'Give a short, generic grocery name in lower case, such as "eggs", "spinach" or "black beans" '
                    '(no brands, no quantities). If no food item is clearly visible, set recognized to false '
                    'and food_name to an empty string.'
                )},
            ],
        }],
    )
    name = ' '.join(str(result.get('food_name', '')).split())[:100] if isinstance(result, dict) else ''
    if not (isinstance(result, dict) and result.get('recognized')) or not name:
        raise NotRecognized()
    return name
