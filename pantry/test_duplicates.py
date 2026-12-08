from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from .models import Ingredient, PantryItem


class DuplicateWarningTests(TestCase):
    def item(self, name, user=None):
        return PantryItem.objects.create(user=user or self.user, display_name=name, ingredient=Ingredient.resolve(name))

    def setUp(self):
        self.user = User.objects.create_user(username='stocker', password='a-strong-passphrase-928')
        self.client.force_login(self.user)
        self.rice = self.item('Rice')

    def add(self, **extra):
        data = {'display_name': 'rice', 'storage_location': 'fridge', 'expiration_date': ''}
        data.update(extra)
        return self.client.post(reverse('add_item'), data)

    def test_duplicate_warns_and_does_not_save(self):
        r = self.add()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['form'].duplicate, 'rice')
        self.assertContains(r, 'is already in your pantry')
        self.assertEqual(PantryItem.objects.count(), 1)

    def test_confirm_saves_second_item(self):
        r = self.add(confirm_duplicate='rice')
        self.assertRedirects(r, reverse('home') + '#pantry', fetch_redirect_response=False)
        self.assertEqual(PantryItem.objects.count(), 2)

    def test_plural_and_spacing_count_as_duplicate(self):
        self.item('black beans')
        r = self.add(display_name='Black   Bean')
        self.assertIsNotNone(r.context['form'].duplicate)

    def test_changing_the_name_requires_confirmation_for_the_new_duplicate(self):
        self.item('eggs')
        self.assertContains(self.add(display_name='eggs', confirm_duplicate='rice'), 'Save another entry')
        self.assertEqual(PantryItem.objects.count(), 2)

    def test_kept_typo_and_scanned_item_also_warn(self):
        self.item('spinch')
        self.assertContains(self.add(display_name='spinch', keep_as_typed='1'), 'Save another entry')
        response = self.add(scanned='1')
        self.assertContains(response, 'Confirm scanned item')
        self.assertContains(response, 'Save another entry')

    def test_other_users_items_do_not_count(self):
        other = User.objects.create_user(username='neighbor', password='another-passphrase-283')
        self.item('eggs', other)
        r = self.add(display_name='eggs')
        self.assertRedirects(r, reverse('home') + '#pantry', fetch_redirect_response=False)

    def test_new_ingredient_saves_without_warning(self):
        r = self.add(display_name='eggs')
        self.assertRedirects(r, reverse('home') + '#pantry', fetch_redirect_response=False)

    def test_editing_same_item_does_not_warn(self):
        r = self.client.post(reverse('edit_item', args=[self.rice.pk]),
                             {'display_name': 'Rice', 'storage_location': 'freezer', 'expiration_date': ''})
        self.assertRedirects(r, reverse('home') + '#pantry', fetch_redirect_response=False)

    def test_renaming_to_existing_ingredient_warns(self):
        item = self.item('chocolate')
        r = self.client.post(reverse('edit_item', args=[item.pk]),
                             {'display_name': 'rice', 'storage_location': 'pantry', 'expiration_date': ''})
        self.assertIsNotNone(r.context['form'].duplicate)
        item.refresh_from_db()
        self.assertEqual(item.display_name, 'chocolate')

    def test_using_a_suggestion_that_is_a_duplicate_warns(self):
        self.item('spinach')
        r = self.add(display_name='spinch', use_suggestion='spinach')
        self.assertIsNotNone(r.context['form'].duplicate)
        self.assertContains(r, 'value="spinach"')
