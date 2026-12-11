"""Presentation helpers for the "fresh market" look: icons, food pictures and nav state."""
import re

from django import template
from django.utils.safestring import mark_safe

from ._lucide import ICONS

register = template.Library()


@register.simple_tag
def icon(name, size=18):
    """An inline Lucide icon. Decorative: screen readers skip it, so pair it with text or a label."""
    size = int(size)
    return mark_safe(
        f'<svg class="icon" xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 24 24" '
        f'fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" '
        f'aria-hidden="true" focusable="false">{ICONS[name]}</svg>'
    )


# Picture shown beside a pantry item. Decoration only: it never affects matching.
FOOD_ICONS = [
    (r'egg', '🥚'), (r'milk|cream|yog', '🥛'), (r'cheese|parmesan|feta|mozzarella', '🧀'), (r'butter', '🧈'),
    (r'bread|toast|bun|bagel|tortilla|wrap|pita', '🍞'), (r'rice', '🍚'), (r'pasta|spaghetti|noodle|macaroni|penne', '🍝'),
    (r'chicken|turkey', '🍗'), (r'beef|steak|pork|lamb|mince|sausage', '🥩'), (r'bacon|ham', '🥓'),
    (r'fish|salmon|tuna|cod', '🐟'), (r'shrimp|prawn', '🦐'), (r'tomato', '🍅'), (r'potato', '🥔'), (r'carrot', '🥕'),
    (r'onion|shallot|leek', '🧅'), (r'garlic', '🧄'), (r'pepper|chil', '🫑'), (r'broccoli', '🥦'),
    (r'spinach|lettuce|kale|cabbage|salad|green', '🥬'), (r'cucumber|zucchini|courgette', '🥒'), (r'corn', '🌽'),
    (r'mushroom', '🍄'), (r'avocado', '🥑'), (r'bean|lentil|chickpea|pea', '🫘'), (r'banana', '🍌'), (r'apple', '🍎'),
    (r'lemon|lime', '🍋'), (r'orange', '🍊'), (r'berr|grape', '🍓'),
    (r'oil|vinegar|sauce|ketchup|mayo|mustard|stock|broth', '🫙'), (r'flour|sugar|oat|cereal', '🌾'),
    (r'honey|jam|syrup', '🍯'), (r'nut|almond|peanut|cashew', '🥜'), (r'herb|basil|parsley|cilantro|coriander|mint', '🌿'),
    (r'salt|spice|cumin|paprika|curry', '🧂'), (r'tofu', '🧊'),
]
FOOD_PATTERNS = [(re.compile(pattern), picture) for pattern, picture in FOOD_ICONS]
LOCATION_ICONS = {'fridge': '🥗', 'freezer': '❄️', 'pantry': '🥫'}


@register.filter
def food_icon(item):
    lower = item.display_name.lower()
    for pattern, picture in FOOD_PATTERNS:
        if pattern.search(lower):
            return picture
    return LOCATION_ICONS.get(item.storage_location, '🧺')


@register.filter
def location_icon(value):
    return LOCATION_ICONS.get(value, '')


@register.filter
def percent_of(part, whole):
    return round(100 * part / whole) if whole else 0


@register.filter
def initial(user):
    name = (user.get_username() or '').strip()
    return name[:1].upper() or '?'


# Which navigation tab a page belongs to. The pantry page itself is "pantry" or "meals" by URL hash,
# which only the browser knows, so the page script refines it.
NAV_SECTIONS = {
    'home': 'pantry', 'add_item': 'pantry', 'edit_item': 'pantry', 'remove_item': 'pantry', 'scan_item': 'pantry',
    'generate_recipe': 'meals', 'chef': 'chat', 'recipe_box': 'box',
    'preferences': 'more', 'team_invite': 'more', 'delete_account': 'more', 'consent': 'more',
}


@register.simple_tag(takes_context=True)
def nav_current(context, *sections):
    match = getattr(context.get('request'), 'resolver_match', None)
    current = NAV_SECTIONS.get(getattr(match, 'url_name', ''), '')
    return mark_safe(' aria-current="page" data-current="true"') if current in sections else ''
