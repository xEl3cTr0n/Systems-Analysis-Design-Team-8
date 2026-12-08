"""Milan's "Did you mean ...?" flow tests (milan.py branch), ported."""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import Ingredient, PantryItem

HOME = reverse('home') + '#pantry'


class TypoSuggestionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='speller', password='a-strong-passphrase-928')
        self.client.force_login(self.user)

    def add(self, **extra):
        data = {'display_name': 'spinch', 'storage_location': 'pantry', 'expiration_date': ''}
        data.update(extra)
        return self.client.post(reverse('add_item'), data)

    def item(self, name, **extra):
        return PantryItem.objects.create(user=self.user, display_name=name, ingredient=Ingredient.resolve(name), **extra)

    def test_typo_shows_suggestion_and_does_not_save(self):
        r = self.add()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['form'].suggestion, 'spinach')
        self.assertContains(r, 'Did you mean')
        self.assertContains(r, 'Use "spinach"')
        self.assertContains(r, 'id="id_display_name_error"', count=1)
        self.assertContains(r, 'aria-describedby="id_display_name_error"')
        self.assertFalse(PantryItem.objects.exists())

    def test_use_suggestion_saves_standard_label(self):
        r = self.add(use_suggestion='spinach')
        self.assertRedirects(r, HOME, fetch_redirect_response=False)
        item = PantryItem.objects.get()
        self.assertEqual((item.display_name, item.ingredient.name), ('spinach', 'spinach'))

    def test_keep_as_typed_saves_original(self):
        r = self.add(keep_as_typed='1')
        self.assertRedirects(r, HOME, fetch_redirect_response=False)
        self.assertEqual(PantryItem.objects.get().display_name, 'spinch')

    def test_suggestion_keeps_the_request_id(self):
        r = self.add(request_id='5b3c3c55-4a1e-4b6c-9d55-0a6b2f1a3c11')
        self.assertContains(r, '5b3c3c55-4a1e-4b6c-9d55-0a6b2f1a3c11')

    def test_known_name_saves_without_prompt(self):
        self.assertRedirects(self.add(display_name='Eggs'), HOME, fetch_redirect_response=False)

    def test_unrelated_name_saves_without_prompt(self):
        self.assertRedirects(self.add(display_name='chocolate'), HOME, fetch_redirect_response=False)

    def test_editing_kept_typo_without_renaming_does_not_ask_again(self):
        item = self.item('spinch')
        r = self.client.post(reverse('edit_item', args=[item.pk]),
                             {'display_name': 'spinch', 'storage_location': 'fridge', 'expiration_date': ''})
        self.assertRedirects(r, HOME, fetch_redirect_response=False)
        item.refresh_from_db()
        self.assertEqual(item.storage_location, 'fridge')

    def test_editing_to_new_typo_asks(self):
        item = self.item('chocolate')
        r = self.client.post(reverse('edit_item', args=[item.pk]),
                             {'display_name': 'egss', 'storage_location': 'pantry', 'expiration_date': ''})
        self.assertEqual(r.context['form'].suggestion, 'eggs')

    def test_other_users_items_are_not_offered_as_suggestions(self):
        other = User.objects.create_user(username='other', password='another-passphrase-283')
        PantryItem.objects.create(user=other, display_name='Prescription pills', ingredient=Ingredient.resolve('prescription pills'))
        self.item('homemade granola')
        r = self.client.get(reverse('add_item'))
        self.assertNotContains(r, 'prescription pills')
        self.assertContains(r, '<option value="spinach">')
        categories = {entry['name']: entry['category'] for entry in r.context['catalog_entries']}
        self.assertEqual(categories['spinach'], 'produce')
        self.assertEqual(categories['homemade granola'], '')
        self.assertNotIn('prescription pills', categories)
