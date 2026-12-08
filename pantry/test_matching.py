"""Milan's matching, exclusion and suggestion tests (milan.py branch), ported.

They run against Milan's five original sample recipes, loaded into the
catalog for each test (the other curated recipes are archived).
"""
from django.contrib.auth.models import User
from django.test import TestCase

from .catalog import load_catalog
from .forms import ItemForm
from .matching import ingredient_key, suggest
from .models import Ingredient, IngredientExclusion, PantryItem, Recipe, RecipeIngredient
from .recipes import blocked_ingredient_ids, exclusion_terms, recommend

SAMPLES = [
    ('Spinach egg rice bowl', 15, ['eggs', 'rice', 'spinach']),
    ('Tomato & egg skillet', 20, ['eggs', 'tomatoes', 'spinach']),
    ('Black bean rice bowl', 15, ['black beans', 'rice', 'tomatoes']),
    ('Spinach tomato omelet', 10, ['eggs', 'spinach', 'tomatoes']),
    ('Bean & egg breakfast bowl', 12, ['black beans', 'eggs', 'rice']),
]
FULL_PANTRY = ['eggs', 'rice', 'spinach', 'tomatoes', 'black beans']


def load(recipes):
    load_catalog(Ingredient, Recipe, RecipeIngredient, {'recipes': [
        {'title': t, 'minutes': m, 'required': i, 'steps': ['Cook.']} for t, m, i in recipes
    ]})


class MatchingBase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='matcher', password='a-strong-passphrase-928')
        load(SAMPLES)

    def pantry(self, *names):
        for name in names:
            PantryItem.objects.create(user=self.user, display_name=name.strip() or name,
                                      ingredient=Ingredient.resolve(name))

    def exclude(self, text):
        for part in text.split(','):
            if part.strip():
                IngredientExclusion.objects.get_or_create(user=self.user, ingredient=Ingredient.resolve(part))

    def names(self, max_minutes=None):
        items = list(PantryItem.objects.filter(user=self.user))
        blocked = blocked_ingredient_ids(exclusion_terms(self.user))
        return [m.recipe.title for m in recommend(items, blocked, max_minutes)]


class MatchingTests(MatchingBase):
    def test_full_pantry_returns_all_five_samples(self):
        self.pantry(*FULL_PANTRY)
        self.assertEqual(len(self.names()), 5)

    def test_empty_pantry_returns_nothing(self):
        self.assertEqual(self.names(), [])

    def test_missing_one_required_ingredient_excludes_recipe(self):
        self.pantry('eggs', 'rice')
        self.assertNotIn('Spinach egg rice bowl', self.names())

    def test_extra_pantry_items_do_not_block_match(self):
        self.pantry('eggs', 'rice', 'spinach', 'chocolate')
        self.assertIn('Spinach egg rice bowl', self.names())

    def test_capitalization_and_outer_spaces_are_ignored(self):
        self.pantry(' EGGS ', 'Rice', 'spinach  ')
        self.assertIn('Spinach egg rice bowl', self.names())

    def test_preexisting_singular_catalog_entry_still_matches(self):
        legacy = Ingredient.objects.create(name='egg')
        PantryItem.objects.create(user=self.user, display_name='Egg', ingredient=legacy)
        self.pantry('rice', 'spinach')
        self.assertIn('Spinach egg rice bowl', self.names())

    def test_time_filter_combines_with_ingredients(self):
        self.pantry(*FULL_PANTRY)
        self.assertEqual(self.names(10), ['Spinach tomato omelet'])

    def test_results_are_capped_at_five(self):
        load([(f'Rice dish {n}', 10, ['rice']) for n in range(7)])
        self.pantry('rice')
        self.assertEqual(len(self.names()), 5)


class ExclusionTests(MatchingBase):
    def setUp(self):
        super().setUp()
        self.pantry(*FULL_PANTRY)

    def test_exclusion_removes_recipes_with_that_ingredient(self):
        self.exclude('spinach')
        self.assertEqual(set(self.names()), {'Black bean rice bowl', 'Bean & egg breakfast bowl'})

    def test_exclusion_ignores_case_and_spaces(self):
        self.exclude('  SPINACH ')
        self.assertEqual(set(self.names()), {'Black bean rice bowl', 'Bean & egg breakfast bowl'})

    def test_multiple_exclusions(self):
        self.exclude('spinach, eggs')
        self.assertEqual(self.names(), ['Black bean rice bowl'])

    def test_blank_entries_are_ignored(self):
        self.exclude(' , ,')
        self.assertEqual(len(self.names()), 5)

    def test_unrelated_exclusion_has_no_effect(self):
        self.exclude('peanuts')
        self.assertEqual(len(self.names()), 5)

    def test_singular_exclusion_catches_plural_ingredient(self):
        self.exclude('egg')
        self.assertEqual(self.names(), ['Black bean rice bowl'])


class NormalizationTests(MatchingBase):
    def test_singular_pantry_name_matches_plural_recipe(self):
        self.pantry('egg', 'rice', 'spinach')
        self.assertIn('Spinach egg rice bowl', self.names())

    def test_extra_inner_spaces_still_match(self):
        self.pantry('eggs', 'rice', 'spinach', 'tomatoes', 'black  beans')
        self.assertIn('Black bean rice bowl', self.names())

    def test_egg_exclusion_does_not_block_eggplant(self):
        load([('Eggplant stir fry', 15, ['eggplant'])])
        self.pantry('eggplant')
        self.exclude('egg')
        self.assertEqual(self.names(), ['Eggplant stir fry'])
        self.exclude('eggplant')
        self.assertEqual(self.names(), [])

    def test_word_exclusion_blocks_multiword_ingredient(self):
        self.pantry(*FULL_PANTRY)
        self.exclude('bean')
        names = self.names()
        self.assertNotIn('Black bean rice bowl', names)
        self.assertNotIn('Bean & egg breakfast bowl', names)

    def test_singular_rules(self):
        self.assertEqual(ingredient_key('Berries'), ('berry',))
        self.assertEqual(ingredient_key('tomatoes'), ingredient_key('tomatos'))
        self.assertEqual(ingredient_key('glass'), ('glass',))


class SuggestionTests(MatchingBase):
    def known(self):
        return Ingredient.curated().values_list('name', flat=True)

    def test_standard_label_handles_case_spacing_and_plural(self):
        self.assertEqual(Ingredient.standard_label('Egg'), 'eggs')
        self.assertEqual(Ingredient.standard_label(' black   Bean '), 'black beans')
        self.assertEqual(Ingredient.standard_label('tomatos'), 'tomatoes')

    def test_misspellings_get_a_suggestion(self):
        self.assertEqual(suggest('spinch', self.known()), 'spinach')
        self.assertEqual(suggest('egss', self.known()), 'eggs')

    def test_no_suggestion_for_known_or_unrelated_names(self):
        self.assertIsNone(suggest('eggs', self.known()))
        self.assertIsNone(suggest('chocolate', self.known()))

    def test_names_other_users_added_are_not_suggested(self):
        Ingredient.resolve('spinch')  # someone kept a typo; it is not curated
        self.assertEqual(suggest('spinchh', self.known()), 'spinach')
        self.assertIsNone(Ingredient.standard_label('spinch'))


class ItemFormNameTests(MatchingBase):
    def clean(self, name):
        form = ItemForm({'display_name': name, 'storage_location': 'pantry', 'expiration_date': ''})
        self.assertTrue(form.is_valid(), form.errors)
        return form.cleaned_data['display_name']

    def test_inner_spaces_are_collapsed(self):
        self.assertEqual(self.clean('  Brown   rice '), 'Brown rice')

    def test_plural_is_standardized_to_catalog_name(self):
        self.assertEqual(self.clean('Egg'), 'eggs')

    def test_case_only_difference_keeps_user_text(self):
        self.assertEqual(self.clean('Rice'), 'Rice')
