"""Conservative timing checks for new time-limited AI recipes."""

import re
from fractions import Fraction
from math import ceil


SMALL_NUMBERS = {
    word: number for number, word in enumerate((
        'zero one two three four five six seven eight nine ten eleven twelve thirteen '
        'fourteen fifteen sixteen seventeen eighteen nineteen'
    ).split())
}
TENS = dict(zip('twenty thirty forty fifty sixty seventy eighty ninety'.split(), range(20, 100, 10)))
WORDS = '|'.join(SMALL_NUMBERS)
TENS_WORDS = '|'.join(TENS)
AMOUNT = (
    rf'(?:[0-9]+(?:\.[0-9]+|/[0-9]+)?|[¼½¾]|'
    rf'(?:{TENS_WORDS})(?:[- ](?:{WORDS}))?|{WORDS}|'
    r'(?:half|a quarter|three quarters)(?: of)?(?: an?)?|a couple of|a few|several|an?)'
)
DURATION = re.compile(
    rf'(?<![\w.])(?P<amount>{AMOUNT})'
    rf'(?:\s*(?:[-–—]|to)\s*(?P<upper>{AMOUNT}))?'
    r'(?:[\s-]+|(?<=[0-9¼½¾]))'
    r'(?P<unit>hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)\b'
)
ACTIONS = re.compile(
    r'\s*;\s*|(?<=[.!?])\s+|,?\s+(?:and\s+then|then|while)\s+|'
    r'\s+and\s+(?=(?:boil|cook|bake|roast|simmer|preheat|chill|drain|rest|serve)\b)'
)

PASTA = r'(?:pasta|noodles?|spaghetti|macaroni|penne|fettuccine|linguine|fusilli|rigatoni)'
RICE = r'(?:rice|quinoa)'
COOKING = re.compile(r'\b(?:boil|cook|simmer)\b')
PACKAGE_PREP = re.compile(r'\b(?:prepare|follow)\b.*\b(?:package|packet)\b.*\b(?:directions|instructions)\b')
BOILING_WATER = re.compile(r'^\s*boil (?:the |some |a pot of )?water\b')
PRECOOKED = r'(?:cooked|precooked|pre-cooked|leftover|ready-to-eat|ready-to-serve)'
SHORT_COOK = r'(?:fresh|instant|quick-cook|quick-cooking)'
PROTEIN_HEAT = re.compile(r'\b(?:cook|boil|fry|sear|grill|bake|roast|simmer|microwave|poach|steam)\b')
RAW_PROTEIN = re.compile(r'\braw (?:ground |boneless |skinless )*(chicken|turkey|pork|beef|fish|salmon)\b')

# These are lower bounds for common actions, including some that models omit
# from a total. They deliberately leave room for quicker techniques.
ACTION_MINIMUMS = (
    (re.compile(r'\bpreheat\b.*\b(?:oven|air fryer)\b'), 300),
    (re.compile(r'\b(?:preheat|warm|heat)\b.*\b(?:pan|skillet|griddle|wok)\b'), 30),
    (re.compile(r'\bbring\b.*\b(?:to (?:a |the )?boil|to boiling)\b'), 90),
    (re.compile(r'\b(?:bake|roast)\b'), 180),
    (re.compile(r'\b(?:freeze|let\s+(?:the\s+)?dough\s+rise)\b'), 600),
    (re.compile(r'\b(?:chill|refrigerate)\b.*\b(?:to|until)\s+(?:it\s+)?sets?\b'), 600),
    (re.compile(r'\bsoak\b.*\b(?:dry|dried)\s+(?:beans|chickpeas)\b'), 1800),
    (re.compile(r'\b(?:dice|chop|mince|peel|slice|grate)\b'), 10),
    (re.compile(r'\b(?:rinse|wash|drain|stir|mix|toss|combine|assemble|spread|serve)\b'), 5),
)


def _amount(value):
    fractions = {
        '¼': Fraction(1, 4), '½': Fraction(1, 2), '¾': Fraction(3, 4),
        'half': Fraction(1, 2), 'a quarter': Fraction(1, 4), 'three quarters': Fraction(3, 4),
    }
    words = value.replace('-', ' ').split()
    if words[0] in TENS:
        return TENS[words[0]] + (SMALL_NUMBERS[words[1]] if len(words) == 2 else 0)
    if value in SMALL_NUMBERS:
        return SMALL_NUMBERS[value]
    for label, fraction in fractions.items():
        if value == label or value.startswith(label + ' '):
            return fraction
    approximate = {'a': 1, 'an': 1, 'a couple of': 2, 'a few': 3, 'several': 4}
    if value in approximate:
        return approximate[value]
    try:
        return Fraction(value)
    except ZeroDivisionError as exc:
        raise ValueError('invalid duration in instruction') from exc


def _stated_seconds(action):
    if re.search(r'\bovernight\b', action):
        # Even a short overnight rest exceeds the supported two-hour limit.
        return 8 * 60 * 60
    total = 0
    for match in DURATION.finditer(action):
        amount = _amount(match['amount'])
        if match['upper']:
            amount = max(amount, _amount(match['upper']))
        total += amount * {'h': 3600, 'm': 60, 's': 1}[match['unit'][0]]
    return total


def _grain_minimum(action, ingredients):
    if not (COOKING.search(action) or PACKAGE_PREP.search(action)):
        return 0
    if BOILING_WATER.search(action):
        return 90
    mentioned = re.search(rf'\b(?:{PASTA}|{RICE})\b', action)

    # Use the named ingredient first, with the ingredients list as context
    # for cases such as "cook until al dente."
    bounds = []
    for grain, dry_floor in ((PASTA, 300), (RICE, 600)):
        if mentioned and not re.fullmatch(grain, mentioned[0]):
            continue
        names = [name for name in ingredients if re.search(rf'\b{grain}\b', name)]
        if not mentioned and (not names or not re.search(r'\b(?:boil|tender|al dente|package|packet)\b', action)):
            continue
        context = ' '.join([action, *names])
        if re.search(rf'\b(?:dry|dried|uncooked)\s+{grain}\b', context):
            bounds.append(dry_floor)
        elif not re.search(rf'\b{PRECOOKED}\s+{grain}\b', context):
            bounds.append(90 if re.search(rf'\b{SHORT_COOK}\s+{grain}\b', context) else dry_floor)
    return max(bounds, default=0)


def _protein_minimum(action, ingredients):
    if not PROTEIN_HEAT.search(action):
        return 0
    if RAW_PROTEIN.search(action):
        return 120
    for name in ingredients:
        protein = RAW_PROTEIN.search(name)
        if protein and re.search(rf'\b{protein[1]}\b', action):
            return 120
    return 0


def _step_minimum(step, ingredients):
    total = 0
    for action in ACTIONS.split(step.casefold()):
        action_floor = max((seconds for pattern, seconds in ACTION_MINIMUMS if pattern.search(action)), default=0)
        total += max(
            _stated_seconds(action), _grain_minimum(action, ingredients),
            _protein_minimum(action, ingredients), action_floor,
        )
    return ceil(total)


def validate_elapsed_time(proposal, steps, ingredients, max_minutes):
    """Return elapsed whole seconds using sequential steps, or raise ValueError.

    Compare the independent estimates before any display conversion. Unknown
    actions still use the supplied step duration.
    """
    elapsed = proposal.get('elapsed_seconds')
    step_seconds = proposal.get('step_seconds')
    if type(elapsed) is not int or elapsed <= 0:
        raise ValueError('missing or invalid elapsed seconds')
    if (not isinstance(step_seconds, list) or len(step_seconds) != len(steps)
            or any(type(seconds) is not int or seconds <= 0 for seconds in step_seconds)):
        raise ValueError('missing or invalid step durations')

    cap = max_minutes * 60
    effective = max(elapsed, sum(
        max(seconds, _step_minimum(step, ingredients))
        for seconds, step in zip(step_seconds, steps)
    ))
    if effective > cap:
        raise ValueError(f'required elapsed time {effective} seconds exceeds {cap} seconds')
    return effective
