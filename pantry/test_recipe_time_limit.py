from unittest import mock

from django.test import override_settings
from django.urls import reverse

from . import ai, gemini
from .models import ConsentRecord, SavedRecipe
from .tests import Base


@override_settings(PANTRYPAL_AI_PROVIDER='gemini')
class RecipeTimeLimitFlowTests(Base):
    url = reverse('generate_recipe')

    def setUp(self):
        super().setUp()
        self.allow(ConsentRecord.RECIPE_GENERATION)
        for name in ('canned chickpeas', 'cherry tomatoes', 'dry pasta'):
            self.add(name)

    def salad(self, elapsed_seconds=45):
        return {
            'title': 'Chickpea and tomato salad',
            'ingredients': ['canned chickpeas', 'cherry tomatoes'],
            'instructions': [
                'Open and drain the can of chickpeas.',
                'Rinse the cherry tomatoes.',
                'Toss both in a bowl and serve.',
            ],
            'est_cook_minutes': 1,
            'elapsed_seconds': elapsed_seconds,
            'step_seconds': [15, 10, elapsed_seconds - 25],
            'effort_level': 'low',
            'cleanup_level': 'minimal',
            'no_fit': False,
        }

    def generate(self, proposal, time='1', mode='have'):
        with mock.patch.object(gemini, 'generate', return_value=(proposal, [])):
            return self.client.post(self.url, {'time': time, 'mode': mode})

    def assert_no_fit(self, response):
        self.assertEqual(response.context['kind'], 'no_fit')
        self.assertContains(response, 'No recipe fits this time limit')
        self.assertNotContains(response, ai.RECIPE_UNAVAILABLE)
        self.assertFalse(SavedRecipe.objects.filter(owner=self.user).exists())

    def test_boiling_dry_pasta_cannot_pass_with_a_one_minute_estimate(self):
        proposal = {
            **self.salad(60),
            'title': 'Tomato pasta',
            'ingredients': ['dry pasta', 'cherry tomatoes'],
            'instructions': ['Boil the dry pasta until al dente.', 'Add the tomatoes and serve.'],
            'step_seconds': [45, 15],
        }
        response = self.generate(proposal)
        self.assert_no_fit(response)
        self.assertNotContains(response, proposal['title'])

    def test_ready_to_eat_recipe_passes_under_and_at_the_exact_limit(self):
        for seconds in (45, 60):
            with self.subTest(seconds=seconds):
                proposal = self.salad(seconds)
                response = self.generate(proposal)
                self.assertEqual(response.context['kind'], 'ok')
                self.assertContains(response, proposal['title'])
                self.assertContains(response, '1 min')
                self.assertEqual(SavedRecipe.objects.filter(owner=self.user).first().data['est_cook_minutes'], 1)

    def test_exact_seconds_exceeding_limit_are_rejected_before_display(self):
        self.assert_no_fit(self.generate(self.salad(61)))

    def test_required_step_durations_override_a_lower_reported_total(self):
        proposal = self.salad(60)
        proposal['step_seconds'][-1] += 1
        self.assert_no_fit(self.generate(proposal))

    def test_required_wait_in_the_instructions_counts_toward_the_limit(self):
        proposal = self.salad(60)
        proposal['instructions'][-1:] = [
            'Toss both in a bowl.',
            'Let the salad sit for 2 minutes before serving.',
        ]
        proposal['step_seconds'] = [15, 10, 10, 25]
        self.assert_no_fit(self.generate(proposal))

    def test_retry_uses_changed_limit_and_keeps_extra_ingredients_enabled(self):
        self.exclude('peanuts')
        proposal = {
            **self.salad(61),
            'ingredients': ['canned chickpeas', 'cherry tomatoes', 'basil'],
            'instructions': [
                'Open and drain the can of chickpeas.',
                'Rinse the cherry tomatoes and basil.',
                'Toss everything in a bowl and serve.',
            ],
        }
        with mock.patch.object(gemini, 'generate', return_value=(proposal, [])) as provider:
            first = self.client.post(self.url, {'time': '1', 'mode': 'extra'})
            self.assert_no_fit(first)
            self.assertContains(first, 'id="retry-time" name="time" type="number"')
            self.assertContains(first, '<input type="hidden" name="mode" value="extra">', html=True)
            self.assertContains(first, 'id="generating"')

            retry = self.client.post(self.url, {'time': '2', 'mode': first.context['mode']})

        self.assertEqual(retry.context['kind'], 'ok')
        self.assertContains(retry, 'To buy: <strong>basil</strong>')
        self.assertEqual(retry.context['recipe']['est_cook_minutes'], 2)
        self.assertEqual(provider.call_count, 2)
        for seconds, call in zip((60, 120), provider.call_args_list):
            self.assertIn(f'{seconds} seconds', call.args[1])
            self.assertIn('peanuts', call.args[1])
            self.assertIn('extra ingredients', call.kwargs['system'])

    def test_provider_no_fit_is_distinct_from_provider_failure(self):
        self.assert_no_fit(self.generate({'no_fit': True}))
        with mock.patch.object(gemini, 'generate', side_effect=ai.AIUnavailable('timeout')):
            response = self.client.post(self.url, {'time': '1'})
        self.assertEqual(response.context['kind'], 'unavailable')
        self.assertContains(response, ai.RECIPE_UNAVAILABLE)
        self.assertContains(response, 'Curated recipes you can make instead')
