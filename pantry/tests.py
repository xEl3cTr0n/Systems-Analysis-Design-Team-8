import json
import uuid
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import DatabaseError, IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import ai
from .catalog import CatalogError, load_catalog, validate_catalog
from .matching import ingredient_key
from .models import ConsentRecord, Ingredient, IngredientExclusion, PantryItem, Recipe, RecipeIngredient
from .recipes import MODE_EXTRA, blocked_ingredient_ids, exclusion_terms, recommend

PASSWORD = 'a-strong-passphrase-928'
PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 64


class Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='student', password=PASSWORD)
        self.other = User.objects.create_user(username='other', password='another-passphrase-283')
        self.client.force_login(self.user)

    def add(self, name, user=None, days=None, **extra):
        return PantryItem.objects.create(
            user=user or self.user, display_name=name, ingredient=Ingredient.resolve(name),
            expiration_date=None if days is None else timezone.localdate() + timedelta(days=days), **extra,
        )

    def exclude(self, *names):
        for name in names:
            IngredientExclusion.objects.create(user=self.user, ingredient=Ingredient.resolve(name))

    def allow(self, purpose):
        ConsentRecord.grant(self.user, purpose)


class CatalogAndSchemaTests(Base):
    def test_seeded_catalog_is_present(self):
        self.assertGreaterEqual(Recipe.objects.filter(source_type='curated').count(), 10)
        for recipe in Recipe.objects.all():
            self.assertTrue(recipe.lines.filter(is_required=True).exists(), recipe.title)

    def test_ingredient_normalization_and_plurals(self):
        eggs = Ingredient.objects.get(name='eggs')
        self.assertEqual(Ingredient.resolve('  EGGS '), eggs)
        self.assertEqual(Ingredient.resolve('egg'), eggs)
        self.assertEqual(Ingredient.resolve('Tomato'), Ingredient.objects.get(name='tomatoes'))
        self.assertEqual(Ingredient.resolve('Black   Beans'), Ingredient.objects.get(name='black beans'))
        new = Ingredient.resolve('Dragon Fruit')
        self.assertEqual(new.name, 'dragon fruit')
        self.assertIsNone(Ingredient.find('unknown thing'))

    def test_database_rejects_invalid_rows(self):
        ingredient = Ingredient.objects.get(name='rice')
        bad = [
            lambda: PantryItem.objects.create(user=self.user, ingredient=ingredient, display_name='   '),
            lambda: PantryItem.objects.create(user=self.user, ingredient=ingredient, display_name='Rice', storage_location='attic'),
            lambda: Recipe.objects.create(title='Too long', est_cook_minutes=121, instructions='x'),
            lambda: Recipe.objects.create(title='  ', est_cook_minutes=5, instructions='x'),
            lambda: Recipe.objects.create(title='Bad effort', est_cook_minutes=5, instructions='x', effort_level='extreme'),
            lambda: Ingredient.objects.create(name=' '),
        ]
        for create in bad:
            with self.assertRaises(IntegrityError), transaction.atomic():
                create()

    def test_ingredient_in_use_cannot_be_deleted(self):
        item = self.add('Rice')
        from django.db.models import RestrictedError
        with self.assertRaises(RestrictedError):
            item.ingredient.delete()

    def test_one_active_consent_per_purpose(self):
        ConsentRecord.objects.create(user=self.user, purpose=ConsentRecord.RECIPE_GENERATION)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ConsentRecord.objects.create(user=self.user, purpose=ConsentRecord.RECIPE_GENERATION)
        ConsentRecord.withdraw(self.user, ConsentRecord.RECIPE_GENERATION)
        ConsentRecord.grant(self.user, ConsentRecord.RECIPE_GENERATION)
        self.assertEqual(ConsentRecord.objects.filter(user=self.user).count(), 2)
        self.assertTrue(ConsentRecord.active_for(self.user, ConsentRecord.RECIPE_GENERATION))

    def test_catalog_validation_rejects_bad_recipes(self):
        good = {'title': 'T', 'minutes': 5, 'required': ['rice'], 'steps': ['Cook.']}
        validate_catalog({'recipes': [good]})
        for change in [{'required': []}, {'minutes': 0}, {'minutes': 121}, {'steps': []}, {'title': ' '},
                       {'effort': 'extreme'}, {'optional': ['rice']}]:
            with self.assertRaises(CatalogError):
                validate_catalog({'recipes': [{**good, **change}]})

    def test_load_recipes_is_idempotent_and_archives_removed(self):
        before = Recipe.objects.count()
        call_command('load_recipes', stdout=StringIO())
        self.assertEqual(Recipe.objects.count(), before)
        load_catalog(Ingredient, Recipe, RecipeIngredient, {
            'recipes': [{'title': 'Plain rice', 'minutes': 20, 'required': ['rice'], 'steps': ['Cook the rice.']}],
        })
        self.assertEqual(Recipe.objects.filter(is_archived=False).count(), 1)
        self.assertEqual(Recipe.objects.count(), before + 1)


class PantryFlowTests(Base):
    def test_pantry_add_edit_cancel_remove_and_isolation(self):
        r = self.client.post(reverse('add_item'), {'display_name': ' Rice ', 'storage_location': 'pantry', 'expiration_date': ''})
        self.assertRedirects(r, reverse('home') + '#pantry')
        item = PantryItem.objects.get(user=self.user)
        self.assertEqual((item.display_name, item.ingredient.name), ('Rice', 'rice'))
        self.client.post(reverse('edit_item', args=[item.pk]), {'display_name': 'Brown rice', 'storage_location': 'fridge', 'expiration_date': ''})
        item.refresh_from_db()
        self.assertEqual((item.display_name, item.storage_location, item.ingredient.name), ('Brown rice', 'fridge', 'brown rice'))
        self.assertEqual(self.client.get(reverse('remove_item', args=[item.pk])).status_code, 200)
        self.assertTrue(PantryItem.objects.filter(pk=item.pk).exists())
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(reverse('remove_item', args=[item.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('edit_item', args=[item.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse('home')), 'Brown rice')
        self.client.force_login(self.user)
        self.client.post(reverse('remove_item', args=[item.pk]))
        self.assertFalse(PantryItem.objects.filter(pk=item.pk).exists())

    def test_blank_name_and_invalid_date_do_not_save(self):
        for values in [{'display_name': '   ', 'storage_location': 'pantry', 'expiration_date': ''},
                       {'display_name': 'Rice', 'storage_location': 'pantry', 'expiration_date': '2026-02-30'}]:
            response = self.client.post(reverse('add_item'), values)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context['form'].errors)
        self.assertContains(self.client.post(reverse('add_item'), {'display_name': ' ', 'storage_location': 'pantry'}),
                            'Ingredient name is required.')
        self.assertFalse(PantryItem.objects.exists())

    def test_add_form_issues_a_request_id(self):
        form = self.client.get(reverse('add_item')).context['form']
        self.assertIsInstance(form.initial['request_id'], uuid.UUID)

    def test_repeated_confirm_saves_exactly_one_item(self):
        """SD-02 / US-09 AC-01: a double tap or a retry with the same ID is safe."""
        rid = str(uuid.uuid4())
        data = {'display_name': 'Eggs', 'storage_location': 'fridge', 'request_id': rid}
        first = self.client.post(reverse('add_item'), data)
        second = self.client.post(reverse('add_item'), data)
        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 302)
        self.assertEqual(PantryItem.objects.filter(user=self.user).count(), 1)
        # A new confirmation step (new ID) can add a second carton of eggs.
        repeat = {**data, 'request_id': str(uuid.uuid4())}
        warning = self.client.post(reverse('add_item'), repeat)
        self.assertContains(warning, 'Save another entry')
        self.client.post(reverse('add_item'), {**repeat, 'confirm_duplicate': 'Eggs'})
        self.assertEqual(PantryItem.objects.filter(user=self.user).count(), 2)
        # Another user's request ID never collides.
        self.client.force_login(self.other)
        self.client.post(reverse('add_item'), data)
        self.assertEqual(PantryItem.objects.filter(user=self.other).count(), 1)

    def test_failed_save_keeps_the_form_and_shows_no_success(self):
        """SD-02 3a/4a: 'Could not save item. Try again.' and the suggestion stays on screen."""
        rid = str(uuid.uuid4())
        with mock.patch.object(PantryItem, 'save', side_effect=DatabaseError('down')), self.assertLogs('pantry'):
            response = self.client.post(reverse('add_item'), {
                'display_name': 'Spinach', 'storage_location': 'fridge', 'request_id': rid, 'scanned': '1',
            })
        self.assertEqual(response.status_code, 503)
        self.assertContains(response, 'Could not save item. Try again.', status_code=503)
        self.assertContains(response, 'value="Spinach"', status_code=503)
        self.assertContains(response, rid, status_code=503)
        self.assertNotContains(response, 'saved to your pantry', status_code=503)
        self.assertFalse(PantryItem.objects.exists())
        # Retrying with the same request ID now works and saves once.
        self.client.post(reverse('add_item'), {'display_name': 'Spinach', 'storage_location': 'fridge', 'request_id': rid})
        self.assertEqual(PantryItem.objects.count(), 1)

    def test_failed_remove_keeps_item(self):
        item = self.add('Rice')
        with mock.patch.object(PantryItem, 'delete', side_effect=DatabaseError('down')), self.assertLogs('pantry'):
            response = self.client.post(reverse('remove_item', args=[item.pk]))
        self.assertContains(response, 'Could not remove item. Try again.', status_code=503)
        self.assertNotContains(response, 'Ingredient removed', status_code=503)
        self.assertTrue(PantryItem.objects.filter(pk=item.pk).exists())

    def test_pantry_read_retries_once_then_reports(self):
        self.add('Rice')
        real = PantryItem.objects.filter
        calls = {'n': 0}

        def flaky(*args, **kwargs):
            calls['n'] += 1
            if calls['n'] == 1:
                raise DatabaseError('blip')
            return real(*args, **kwargs)

        with mock.patch.object(PantryItem.objects, 'filter', side_effect=flaky), self.assertLogs('pantry'):
            self.assertContains(self.client.get(reverse('home')), 'Rice')
        with mock.patch.object(PantryItem.objects, 'filter', side_effect=DatabaseError('down')) as failing, \
                self.assertLogs('pantry'):
            response = self.client.get(reverse('home'))
        self.assertEqual(failing.call_count, 2)
        self.assertContains(response, "We couldn&#x27;t load your pantry. Try again.", status_code=503)

    def test_date_labels(self):
        item = PantryItem(user=self.user, display_name='Eggs')
        self.assertEqual(item.date_label, 'No date entered')
        item.expiration_date = timezone.localdate() - timedelta(days=1)
        self.assertEqual(item.date_label, 'Entered date has passed')
        self.assertFalse(item.use_soon)
        item.expiration_date = timezone.localdate()
        self.assertEqual(item.date_label, 'Use soon · today')
        item.expiration_date = timezone.localdate() + timedelta(days=3)
        self.assertEqual(item.date_label, 'Use soon')
        self.assertTrue(item.use_soon)
        item.expiration_date = timezone.localdate() + timedelta(days=4)
        self.assertEqual(item.date_label, 'Date entered')

    def test_authentication_required(self):
        client = Client()
        for name in ['home', 'add_item', 'preferences', 'generate_recipe', 'scan_item']:
            self.assertEqual(client.get(reverse(name)).status_code, 302, name)
        self.assertEqual(client.post(reverse('add_item'), {'display_name': 'Rice', 'storage_location': 'pantry'}).status_code, 302)
        self.assertFalse(PantryItem.objects.exists())

    def test_signup_creates_private_account(self):
        self.client.logout()
        response = self.client.post(reverse('signup'), {'username': 'newstudent', 'email': 'New@Example.com',
                                                        'password1': 'Lemon-tree-river-403', 'password2': 'Lemon-tree-river-403'})
        self.assertRedirects(response, reverse('home'))
        self.assertEqual(User.objects.get(username='newstudent').email, 'new@example.com')

    def test_account_deletion_requires_password_and_removes_data(self):
        self.add('Rice')
        self.exclude('milk')
        self.allow(ConsentRecord.RECIPE_GENERATION)
        response = self.client.post(reverse('delete_account'), {'password': 'wrong'})
        self.assertContains(response, 'Password was not correct')
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())
        response = self.client.post(reverse('delete_account'), {'password': PASSWORD})
        self.assertRedirects(response, reverse('login'))
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())
        self.assertFalse(PantryItem.objects.filter(user_id=self.user.pk).exists())
        self.assertFalse(IngredientExclusion.objects.filter(user_id=self.user.pk).exists())
        self.assertFalse(ConsentRecord.objects.filter(user_id=self.user.pk).exists())
        self.assertTrue(Ingredient.objects.filter(name='rice').exists())


class PreferenceTests(Base):
    def test_exclusions_save_cancel_and_clear(self):
        self.client.post(reverse('preferences'), {'exclusions': ' Milk, onion , milk'})
        names = set(IngredientExclusion.objects.filter(user=self.user).values_list('ingredient__name', flat=True))
        self.assertEqual(names, {'milk', 'onions'})
        self.assertEqual(self.client.get(reverse('preferences')).context['form'].initial['exclusions'], 'milk, onions')
        self.client.post(reverse('preferences'), {'exclusions': 'onions, peanut butter'})
        names = set(IngredientExclusion.objects.filter(user=self.user).values_list('ingredient__name', flat=True))
        self.assertEqual(names, {'onions', 'peanut butter'})
        self.client.post(reverse('preferences'), {'exclusions': ''})
        self.assertFalse(IngredientExclusion.objects.filter(user=self.user).exists())

    def test_too_many_exclusions_rejected(self):
        response = self.client.post(reverse('preferences'), {'exclusions': ','.join(f'item{i}' for i in range(51))})
        self.assertContains(response, 'Use up to 50')
        self.assertFalse(IngredientExclusion.objects.exists())

    @override_settings(PANTRYPAL_AI_PROVIDER='demo')
    def test_consent_withdraw_and_regrant(self):
        purpose = ConsentRecord.IMAGE_PROCESSING
        self.client.post(reverse('consent', args=[purpose]), {'next': reverse('scan_item'), 'provider': 'demo'})
        self.assertTrue(ConsentRecord.active_for(self.user, purpose))
        self.client.post(reverse('withdraw_consent', args=[purpose]))
        self.assertFalse(ConsentRecord.active_for(self.user, purpose))
        record = ConsentRecord.objects.get(user=self.user, purpose=purpose)
        self.assertIsNotNone(record.withdrawn_at)
        self.assertFalse(record.is_active)

    @override_settings(PANTRYPAL_AI_PROVIDER='demo')
    def test_consent_next_must_be_local(self):
        response = self.client.post(reverse('consent', args=[ConsentRecord.RECIPE_GENERATION]), {'next': 'https://evil.example/', 'provider': 'demo'})
        self.assertRedirects(response, reverse('home'), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse('consent', args=['marketing'])).status_code, 404)


class RecommendationTests(Base):
    def matches(self, max_minutes=None, mode='have'):
        items = list(PantryItem.objects.filter(user=self.user).select_related('ingredient'))
        return recommend(items, blocked_ingredient_ids(exclusion_terms(self.user)), max_minutes, mode)

    def titles(self, max_minutes=None, mode='have'):
        return [m.recipe.title for m in self.matches(max_minutes, mode)]

    def test_recipe_filters_and_invalid_time(self):
        for name in ['Eggs', 'Rice', 'Spinach']:
            self.add(name)
        response = self.client.get(reverse('home'), {'time': '15'})
        self.assertContains(response, 'Spinach egg rice bowl')
        self.assertNotContains(self.client.get(reverse('home'), {'time': '14'}), 'Spinach egg rice bowl')
        self.client.post(reverse('preferences'), {'exclusions': 'eggs'})
        self.assertNotContains(self.client.get(reverse('home')), 'Spinach egg rice bowl')
        for bad in ['0', '121', '-3', '1.5', 'abc', '١٢']:
            response = self.client.get(reverse('home'), {'time': bad})
            self.assertContains(response, 'Enter a whole number', msg_prefix=bad)
            self.assertEqual(response.context['matches'], [])

    def test_required_ingredients_must_all_be_present(self):
        self.add('eggs')
        self.add('rice')
        self.assertNotIn('Spinach egg rice bowl', self.titles())
        extra = [m for m in self.matches(mode=MODE_EXTRA) if m.recipe.title == 'Spinach egg rice bowl']
        self.assertEqual(extra[0].missing, ['spinach'])

    def test_optional_ingredients_do_not_block_and_excluded_optional_is_skipped(self):
        for name in ['tortillas', 'eggs', 'cheese']:
            self.add(name)
        match = next(m for m in self.matches() if m.recipe.title == 'Cheesy egg quesadilla')
        self.assertEqual(match.optional_other, ['bell peppers'])
        self.exclude('bell peppers')
        match = next(m for m in self.matches() if m.recipe.title == 'Cheesy egg quesadilla')
        self.assertEqual(match.skipped, ['bell peppers'])

    def test_use_soon_items_rank_first_and_limit_is_five(self):
        for name in ['eggs', 'rice', 'spinach', 'tomatoes', 'black beans', 'frozen peas', 'cheese', 'tortillas']:
            self.add(name)
        self.add('frozen peas', days=1)
        matches = self.matches()
        self.assertLessEqual(len(matches), 5)
        self.assertEqual(matches[0].recipe.title, 'Veggie fried rice')
        self.assertEqual(matches[0].uses_soon, ['frozen peas'])

    def test_archived_recipes_are_not_recommended(self):
        for name in ['eggs', 'rice', 'spinach']:
            self.add(name)
        Recipe.objects.filter(title='Spinach egg rice bowl').update(is_archived=True)
        self.assertNotIn('Spinach egg rice bowl', self.titles())


VALID = {
    'title': 'Egg fried rice', 'est_cook_minutes': 15, 'effort_level': 'low', 'cleanup_level': 'minimal',
    'ingredients': ['eggs', 'rice'], 'instructions': ['Cook rice.', 'Fry with eggs.'],
}


class RecipeValidationTests(TestCase):
    def check(self, change=None, pantry=('eggs', 'rice'), excluded=(), limit=None, **kwargs):
        terms = [ingredient_key(e) for e in excluded]
        return ai.validate_recipe({**VALID, **(change or {})}, set(pantry), terms, limit, **kwargs)

    def test_valid_recipe_passes_and_is_cleaned(self):
        recipe = self.check({'title': '  Egg fried rice ', 'ingredients': ['Eggs', ' rice', 'eggs']})
        self.assertEqual(recipe['title'], 'Egg fried rice')
        self.assertEqual(recipe['ingredients'], ['eggs', 'rice'])
        self.assertEqual(recipe['steps'], ['Cook rice.', 'Fry with eggs.'])

    def test_each_rule_rejects(self):
        cases = [
            ({'title': ''}, {}), ({'title': 'x' * 151}, {}), ({'est_cook_minutes': 0}, {}),
            ({'est_cook_minutes': '15'}, {}), ({'est_cook_minutes': True}, {}), ({'ingredients': []}, {}),
            ({'instructions': []}, {}), ({'instructions': ['  ']}, {}),
            ({'ingredients': ['eggs', 'bacon']}, {}),  # not in pantry
            ({}, {'excluded': ('eggs',)}),  # excluded
            ({'est_cook_minutes': 25}, {'limit': 20}),  # over the time limit
        ]
        for change, kwargs in cases:
            with self.assertRaises(ai.RecipeRejected, msg=str(change) + str(kwargs)):
                self.check(change, **kwargs)
        with self.assertRaises(ai.RecipeRejected):
            self.check({'ingredients': ['eggs']})
        with self.assertRaises(ai.RecipeRejected):
            ai.validate_recipe(['not', 'a', 'dict'], {'eggs'}, [], None)

    def test_plural_and_spacing_count_as_available(self):
        recipe = self.check({'ingredients': ['egg', 'Rice']})
        self.assertEqual(recipe['have'], ['egg', 'rice'])

    def test_whole_word_exclusions(self):
        with self.assertRaises(ai.RecipeRejected):
            self.check({'ingredients': ['coconut milk', 'rice']}, pantry=('coconut milk', 'rice'), excluded=('milk',))
        self.check({'ingredients': ['eggplant', 'rice']}, pantry=('eggplant', 'rice'), excluded=('egg',))

    def test_extra_mode_lists_ingredients_to_buy(self):
        recipe = self.check({'ingredients': ['eggs', 'rice', 'scallions']}, allow_extra=True)
        self.assertEqual((recipe['have'], recipe['extra']), (['eggs', 'rice'], ['scallions']))
        with self.assertRaises(ai.RecipeRejected):
            self.check({'ingredients': ['eggs', 'a', 'b', 'c']}, allow_extra=True, max_extra=2)
        with self.assertRaises(ai.RecipeRejected):  # must still use something you have
            self.check({'ingredients': ['bacon']}, allow_extra=True)

    def test_staples_only_when_allowed(self):
        with self.assertRaises(ai.RecipeRejected):
            self.check({'ingredients': ['eggs', 'salt']})
        self.assertEqual(self.check({'ingredients': ['eggs', 'salt', 'cooking oil']}, allow_staples=True)['extra'], [])


@override_settings(PANTRYPAL_AI_PROVIDER='demo')
class AIRecipeFlowTests(Base):
    url = reverse('generate_recipe')

    def setUp(self):
        super().setUp()
        self.allow(ConsentRecord.RECIPE_GENERATION)

    def test_consent_is_requested_first(self):
        ConsentRecord.withdraw(self.user, ConsentRecord.RECIPE_GENERATION)
        self.add('eggs')
        with mock.patch.object(ai, 'request_recipe') as provider:
            response = self.client.post(self.url)
        self.assertRedirects(response, reverse('consent', args=['recipe_generation']) + '?next=%2F%23ai',
                             fetch_redirect_response=False)
        provider.assert_not_called()

    def test_empty_pantry_sends_nothing(self):
        with mock.patch.object(ai, 'request_recipe') as provider:
            response = self.client.post(self.url)
        self.assertContains(response, 'Add pantry items to generate a recipe.')
        provider.assert_not_called()

    def test_one_item_pantry_sends_nothing(self):
        self.add('rice')
        before = list(PantryItem.objects.values_list('id', 'display_name'))
        with mock.patch.object(ai, 'request_recipe') as provider:
            response = self.client.post(self.url)
        self.assertContains(response, 'Add at least two pantry items to generate a recipe.')
        provider.assert_not_called()
        self.assertEqual(list(PantryItem.objects.values_list('id', 'display_name')), before)

    def test_invalid_time_limit_sends_nothing(self):
        self.add('eggs')
        with mock.patch.object(ai, 'request_recipe') as provider:
            response = self.client.post(self.url, {'time': '500'})
        self.assertContains(response, 'Enter a whole number')
        provider.assert_not_called()

    def test_demo_success_is_ai_labeled_and_inventory_unchanged(self):
        self.add('eggs')
        self.add('rice', days=1)
        before = list(PantryItem.objects.values_list('id', 'display_name'))
        response = self.client.post(self.url, {'time': '20'})
        self.assertContains(response, 'AI-GENERATED RECIPE')
        self.assertEqual(response.context['kind'], 'ok')
        self.assertEqual(response.context['recipe']['ingredients'][0], 'rice')  # use-soon first
        self.assertLessEqual(response.context['recipe']['est_cook_minutes'], 20)
        self.assertEqual(list(PantryItem.objects.values_list('id', 'display_name')), before)

    def test_demo_uses_a_quick_assembly_recipe_for_a_one_minute_limit(self):
        self.add('eggs')
        self.add('rice')
        self.assertEqual(self.client.post(self.url, {'time': '1'}).context['kind'], 'no_fit')

        self.add('bread')
        self.add('peanut butter')
        response = self.client.post(self.url, {'time': '1'})
        self.assertEqual(response.context['kind'], 'ok')
        self.assertContains(response, '1 min total')
        self.assertEqual(response.context['recipe']['ingredients'], ['bread', 'peanut butter'])

    def test_valid_two_item_stub_is_displayed_as_ai_recipe(self):
        self.add('eggs')
        self.add('rice')
        with mock.patch.object(ai, 'request_recipe', return_value=VALID) as provider:
            response = self.client.post(self.url)
        provider.assert_called_once()
        self.assertContains(response, 'AI-GENERATED RECIPE')
        self.assertEqual(response.context['kind'], 'ok')
        self.assertEqual(response.context['recipe']['ingredients'], ['eggs', 'rice'])

    def test_single_item_provider_result_is_rejected(self):
        self.add('eggs')
        self.add('rice')
        before = list(PantryItem.objects.values_list('id', 'display_name'))
        with mock.patch.object(ai, 'request_recipe', return_value={**VALID, 'ingredients': ['rice']}) as provider:
            response = self.client.post(self.url)
        provider.assert_called_once()
        self.assertContains(response, ai.RECIPE_REJECTED)
        self.assertNotContains(response, 'AI-GENERATED RECIPE')
        self.assertEqual(list(PantryItem.objects.values_list('id', 'display_name')), before)

    def test_only_non_excluded_pantry_names_are_sent(self):
        self.add('eggs')
        self.add('milk')
        self.add('rice')
        self.exclude('milk')
        with mock.patch.object(ai, 'request_recipe', return_value=VALID) as provider:
            self.client.post(self.url)
        sent = provider.call_args.args[0]
        self.assertEqual(sorted(sent), ['eggs', 'rice'])

    def test_rejected_recipe_is_not_displayed(self):
        self.add('eggs')
        self.add('rice')
        with mock.patch.object(ai, 'request_recipe', return_value={**VALID, 'ingredients': ['eggs', 'bacon']}):
            response = self.client.post(self.url)
        self.assertContains(response, 'Could not generate a recipe matching your pantry and filters. Try again.')
        self.assertNotContains(response, 'Egg fried rice')

    def test_provider_failure_offers_curated_fallback(self):
        for name in ['eggs', 'rice', 'spinach']:
            self.add(name)
        with mock.patch.object(ai, 'request_recipe', side_effect=ai.AIUnavailable('timeout')):
            response = self.client.post(self.url)
        self.assertContains(response, 'AI recipe generation is unavailable. Try again.')
        self.assertContains(response, 'Spinach egg rice bowl')

    def test_get_redirects_home(self):
        self.assertRedirects(self.client.get(self.url), reverse('home') + '#ai', fetch_redirect_response=False)

    @override_settings(PANTRYPAL_AI_PROVIDER='off')
    def test_ai_off_hides_features(self):
        self.assertEqual(self.client.post(self.url).status_code, 404)
        self.assertEqual(self.client.get(reverse('scan_item')).status_code, 404)
        self.assertNotContains(self.client.get(reverse('home')), 'Generate a recipe')


def fake_anthropic(response=None, error=None):
    """A stand-in for the anthropic module and client."""
    import anthropic as real
    client = mock.MagicMock()
    if error is not None:
        client.beta.messages.create.side_effect = error
    else:
        client.beta.messages.create.return_value = response
    return mock.patch.object(ai, '_client', return_value=(real, client)), client


def api_response(payload, stop_reason='end_turn'):
    block = mock.Mock(type='text', text=payload if isinstance(payload, str) else json.dumps(payload))
    return mock.Mock(stop_reason=stop_reason, content=[block])


@override_settings(PANTRYPAL_AI_PROVIDER='anthropic', PANTRYPAL_AI_MODEL='claude-opus-5-5')
class AnthropicProviderTests(TestCase):
    def test_request_shape(self):
        patcher, client = fake_anthropic(api_response(VALID))
        with patcher:
            result = ai.request_recipe(['eggs', 'rice'], 20, ['rice'])
        self.assertEqual(result, VALID)
        kwargs = client.beta.messages.create.call_args.kwargs
        self.assertEqual(kwargs['model'], 'claude-opus-5-5')
        self.assertEqual(kwargs['fallbacks'], 'default')
        schema = kwargs['output_config']['format']['schema']
        self.assertEqual(schema['properties']['ingredients']['items']['enum'], ['eggs', 'rice'])
        self.assertIn('20 minutes', kwargs['messages'][0]['content'])
        self.assertNotIn('student', json.dumps(kwargs['messages']))

    def test_client_has_timeout_and_no_retries(self):
        with mock.patch('anthropic.Anthropic') as constructor:
            ai._client()
        constructor.assert_called_once_with(timeout=30, max_retries=0)

    def test_failures_map_to_unavailable(self):
        import anthropic
        import httpx2
        request = httpx2.Request('POST', 'https://api.anthropic.com/v1/messages')

        def status(code):
            return anthropic.APIStatusError('err', response=httpx2.Response(code, request=request), body=None)

        errors = [anthropic.APITimeoutError(request=request), status(400), status(429), status(500),
                  anthropic.APIConnectionError(request=request)]
        for error in errors:
            patcher, client = fake_anthropic(error=error)
            with patcher, self.assertRaises(ai.AIUnavailable), self.assertLogs('pantry.ai'):
                ai.request_recipe(['eggs'], None)
            self.assertEqual(client.beta.messages.create.call_count, 1)  # no automatic retry

    def test_refusal_truncation_and_bad_json_are_unavailable(self):
        for response in [api_response(VALID, 'refusal'), api_response(VALID, 'max_tokens'), api_response('not json')]:
            patcher, _ = fake_anthropic(response)
            with patcher, self.assertRaises(ai.AIUnavailable), self.assertLogs('pantry.ai'):
                ai.request_recipe(['eggs'], None)

    def test_recognition(self):
        patcher, client = fake_anthropic(api_response({'food': ' black  beans '}))
        with patcher:
            self.assertEqual(ai.recognize_food(PNG, 'image/png'), 'black beans')
        image = client.beta.messages.create.call_args.kwargs['messages'][0]['content'][0]
        self.assertEqual(image['source']['media_type'], 'image/png')
        patcher, _ = fake_anthropic(api_response({'food': None}))
        with patcher, self.assertRaises(ai.NotRecognized):
            ai.recognize_food(PNG, 'image/png')
        patcher, _ = fake_anthropic(api_response({'food': 'stew'}))
        with patcher, self.assertRaises(ai.NotRecognized):
            ai.recognize_food(PNG, 'image/png')
        patcher, _ = fake_anthropic(api_response('not json'))
        with patcher, self.assertRaises(ai.NotRecognized):
            ai.recognize_food(PNG, 'image/png')


@override_settings(PANTRYPAL_AI_PROVIDER='demo')
class ScanFlowTests(Base):
    url = reverse('scan_item')

    def photo(self, name='black_beans.png', data=PNG):
        return SimpleUploadedFile(name, data, content_type='image/png')

    def test_consent_is_requested_first(self):
        response = self.client.get(self.url)
        self.assertRedirects(response, reverse('consent', args=['image_processing']) + '?next=%2Fitems%2Fscan%2F',
                             fetch_redirect_response=False)

    def test_scan_suggests_then_confirm_saves_once(self):
        self.allow(ConsentRecord.IMAGE_PROCESSING)
        response = self.client.post(self.url, {'photo': self.photo()})
        self.assertContains(response, 'Confirm scanned item')
        self.assertFalse(PantryItem.objects.exists())  # nothing saved before confirmation
        form = response.context['form']
        self.assertEqual(form.initial['display_name'], 'black beans')
        data = {'display_name': 'Black beans', 'storage_location': 'pantry', 'scanned': '1',
                'request_id': str(form.initial['request_id'])}
        self.client.post(reverse('add_item'), data)
        self.client.post(reverse('add_item'), data)
        item = PantryItem.objects.get(user=self.user)
        self.assertEqual(item.ingredient.name, 'black beans')

    def test_bad_files_are_rejected(self):
        self.allow(ConsentRecord.IMAGE_PROCESSING)
        response = self.client.post(self.url, {'photo': self.photo('notes.png', b'hello world')})
        self.assertContains(response, 'Use a JPEG, PNG, GIF or WebP photo.')
        with override_settings(PANTRYPAL_SCAN_MAX_BYTES=10):
            response = self.client.post(self.url, {'photo': self.photo()})
        self.assertContains(response, 'too large')

    def test_unrecognized_and_unavailable(self):
        self.allow(ConsentRecord.IMAGE_PROCESSING)
        response = self.client.post(self.url, {'photo': self.photo('IMG_2041.png')})
        self.assertContains(response, 'Could not identify this item. Enter it manually or try another photo')
        with mock.patch.object(ai, 'recognize_food', side_effect=ai.AIUnavailable('500')):
            response = self.client.post(self.url, {'photo': self.photo()})
        self.assertContains(response, 'Food-item scanning is unavailable. Try again or enter manually.')
        self.assertFalse(PantryItem.objects.exists())
