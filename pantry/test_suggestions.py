from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from .models import PantryItem


class TypoSuggestionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='speller', password='a-strong-passphrase-928')
        self.client.force_login(self.user)

    def add(self, **extra):
        data = {'name': 'spinch', 'location': 'pantry', 'expiration_date': ''}
        data.update(extra)
        return self.client.post(reverse('add_item'), data)

    def test_typo_shows_suggestion_and_does_not_save(self):
        r = self.add()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['form'].suggestion, 'spinach')
        self.assertContains(r, 'Did you mean')
        self.assertFalse(PantryItem.objects.exists())

    def test_use_suggestion_saves_standard_label(self):
        r = self.add(use_suggestion='spinach')
        self.assertRedirects(r, reverse('home'))
        self.assertEqual(PantryItem.objects.get().name, 'spinach')

    def test_keep_as_typed_saves_original(self):
        r = self.add(keep_as_typed='1')
        self.assertRedirects(r, reverse('home'))
        self.assertEqual(PantryItem.objects.get().name, 'spinch')

    def test_known_name_saves_without_prompt(self):
        self.assertRedirects(self.add(name='Eggs'), reverse('home'))

    def test_unrelated_name_saves_without_prompt(self):
        self.assertRedirects(self.add(name='chocolate'), reverse('home'))

    def test_editing_kept_typo_without_renaming_does_not_ask_again(self):
        item = PantryItem.objects.create(user=self.user, name='spinch')
        r = self.client.post(reverse('edit_item', args=[item.pk]),
                             {'name': 'spinch', 'location': 'fridge', 'expiration_date': ''})
        self.assertRedirects(r, reverse('home'))
        item.refresh_from_db()
        self.assertEqual(item.location, 'fridge')

    def test_editing_to_new_typo_asks(self):
        item = PantryItem.objects.create(user=self.user, name='chocolate')
        r = self.client.post(reverse('edit_item', args=[item.pk]),
                             {'name': 'egss', 'location': 'pantry', 'expiration_date': ''})
        self.assertEqual(r.context['form'].suggestion, 'eggs')