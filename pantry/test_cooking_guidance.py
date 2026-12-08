from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .catalog import read_catalog, validate_catalog
from .models import Ingredient, IngredientExclusion, PantryItem, Recipe


class CookingGuidanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user('cooking-review')
        for name in ('eggs', 'rice', 'spinach', 'tomatoes', 'soy sauce', 'yogurt', 'bananas'):
            PantryItem.objects.create(user=cls.user, ingredient=Ingredient.resolve(name), display_name=name)

    def setUp(self):
        self.client.force_login(self.user)

    def match(self, response, title):
        return next(match for match in response.context['matches'] if match.recipe.title == title)

    def test_curated_technique_matches_the_recipe_step(self):
        validate_catalog(read_catalog())
        response = self.client.get(reverse('home'))
        omelet = self.match(response, 'Spinach tomato omelet')
        yogurt = self.match(response, 'Yogurt banana bowl')
        self.assertEqual(omelet.guidance['step'], 3)
        self.assertEqual(omelet.guidance['visual'], 'fold')
        self.assertEqual(yogurt.guidance['action'], 'Slice and assemble')
        self.assertNotIn('visual', yogurt.guidance)
        self.assertContains(response, 'Lift and fold')
        self.assertNotContains(response, 'Stir from the bottom in wide circles')

    def test_optional_ingredient_is_left_out_of_cooking_steps_when_excluded(self):
        home = reverse('home')
        title = 'Spinach egg rice bowl'
        response = self.client.get(home)
        self.assertIn('Add a splash of soy sauce.', self.match(response, title).cooking_steps[2])
        IngredientExclusion.objects.create(user=self.user, ingredient=Ingredient.resolve('soy sauce'))
        response = self.client.get(home)
        match = self.match(response, title)
        self.assertIn('soy sauce', match.skipped)
        self.assertEqual(match.cooking_steps[2], 'Serve the eggs and spinach over the rice.')
        self.assertNotContains(response, 'Add a splash of soy sauce.')

    def test_changed_instructions_are_not_adapted_without_review(self):
        title = 'Spinach egg rice bowl'
        Recipe.objects.filter(title=title).update(instructions='Cook.\nStir in soy sauce.')
        IngredientExclusion.objects.create(user=self.user, ingredient=Ingredient.resolve('soy sauce'))
        response = self.client.get(reverse('home'))
        match = self.match(response, title)
        self.assertIsNone(match.guidance)
        self.assertEqual(match.cooking_steps, [])
        self.assertNotContains(response, 'Stir in soy sauce.')
        self.assertContains(response, 'instructions that account for your current exclusions')
