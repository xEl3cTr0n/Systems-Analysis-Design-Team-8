from types import SimpleNamespace
from unittest.mock import patch
from django.test import SimpleTestCase, TestCase
from .forms import ItemForm
from .recipes import matches, standard_label, suggest

FULL_PANTRY = ['eggs', 'rice', 'spinach', 'tomatoes', 'black beans']


def pantry(*names):
    return [SimpleNamespace(name=n) for n in names]


def names(results):
    return [r['name'] for r in results]


class MatchingTests(SimpleTestCase):
    def test_full_pantry_returns_all_five_samples(self):
        self.assertEqual(len(matches(pantry(*FULL_PANTRY), '', None)), 5)

    def test_empty_pantry_returns_nothing(self):
        self.assertEqual(matches([], '', None), [])

    def test_missing_one_required_ingredient_excludes_recipe(self):
        result = names(matches(pantry('eggs', 'rice'), '', None))
        self.assertNotIn('Spinach egg rice bowl', result)

    def test_extra_pantry_items_do_not_block_match(self):
        result = names(matches(pantry('eggs', 'rice', 'spinach', 'chocolate'), '', None))
        self.assertIn('Spinach egg rice bowl', result)

    def test_capitalization_and_outer_spaces_are_ignored(self):
        result = names(matches(pantry(' EGGS ', 'Rice', 'spinach  '), '', None))
        self.assertIn('Spinach egg rice bowl', result)

    def test_time_filter_combines_with_ingredients(self):
        result = names(matches(pantry(*FULL_PANTRY), '', 10))
        self.assertEqual(result, ['Spinach tomato omelet'])

    def test_results_are_capped_at_five(self):
        fake = [{'name': f'Rice dish {n}', 'time': 10, 'ingredients': ['rice'], 'steps': []}
                for n in range(7)]
        with patch('pantry.recipes.RECIPES', fake):
            self.assertEqual(len(matches(pantry('rice'), '', None)), 5)


class ExclusionTests(SimpleTestCase):
    def setUp(self):
        self.items = pantry(*FULL_PANTRY)

    def test_exclusion_removes_recipes_with_that_ingredient(self):
        result = names(matches(self.items, 'spinach', None))
        self.assertEqual(result, ['Black bean rice bowl', 'Bean & egg breakfast bowl'])

    def test_exclusion_ignores_case_and_spaces(self):
        self.assertEqual(names(matches(self.items, '  SPINACH ', None)),
                         names(matches(self.items, 'spinach', None)))

    def test_multiple_exclusions(self):
        result = names(matches(self.items, 'spinach, eggs', None))
        self.assertEqual(result, ['Black bean rice bowl'])

    def test_blank_entries_are_ignored(self):
        self.assertEqual(len(matches(self.items, ' , ,', None)), 5)

    def test_unrelated_exclusion_has_no_effect(self):
        self.assertEqual(len(matches(self.items, 'peanuts', None)), 5)

    def test_singular_exclusion_catches_plural_ingredient(self):
        result = names(matches(self.items, 'egg', None))
        self.assertEqual(result, ['Black bean rice bowl'])


class NormalizationTests(SimpleTestCase):
    def test_singular_pantry_name_matches_plural_recipe(self):
        result = names(matches(pantry('egg', 'rice', 'spinach'), '', None))
        self.assertIn('Spinach egg rice bowl', result)

    def test_extra_inner_spaces_still_match(self):
        items = pantry('eggs', 'rice', 'spinach', 'tomatoes', 'black  beans')
        self.assertIn('Black bean rice bowl', names(matches(items, '', None)))

    def test_egg_exclusion_does_not_block_eggplant(self):
        fake = [{'name': 'Eggplant stir fry', 'time': 15, 'ingredients': ['eggplant'], 'steps': []}]
        with patch('pantry.recipes.RECIPES', fake):
            self.assertEqual(names(matches(pantry('eggplant'), 'egg', None)), ['Eggplant stir fry'])
            self.assertEqual(matches(pantry('eggplant'), 'eggplant', None), [])

    def test_word_exclusion_blocks_multiword_ingredient(self):
        result = names(matches(pantry(*FULL_PANTRY), 'bean', None))
        self.assertNotIn('Black bean rice bowl', result)
        self.assertNotIn('Bean & egg breakfast bowl', result)


class SuggestionTests(SimpleTestCase):
    def test_standard_label_handles_case_spacing_and_plural(self):
        self.assertEqual(standard_label('Egg'), 'eggs')
        self.assertEqual(standard_label(' black   Bean '), 'black beans')
        self.assertEqual(standard_label('tomatos'), 'tomatoes')

    def test_misspellings_get_a_suggestion(self):
        self.assertEqual(suggest('spinch'), 'spinach')
        self.assertEqual(suggest('egss'), 'eggs')

    def test_no_suggestion_for_known_or_unrelated_names(self):
        self.assertIsNone(suggest('eggs'))
        self.assertIsNone(suggest('chocolate'))


class ItemFormNameTests(TestCase):
    def clean(self, name):
        form = ItemForm({'name': name, 'location': 'pantry', 'expiration_date': ''})
        self.assertTrue(form.is_valid(), form.errors)
        return form.cleaned_data['name']

    def test_inner_spaces_are_collapsed(self):
        self.assertEqual(self.clean('  Brown   rice '), 'Brown rice')

    def test_plural_is_standardized_to_recipe_label(self):
        self.assertEqual(self.clean('Egg'), 'eggs')

    def test_case_only_difference_keeps_user_text(self):
        self.assertEqual(self.clean('Rice'), 'Rice')