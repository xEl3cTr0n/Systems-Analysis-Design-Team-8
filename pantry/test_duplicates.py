from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from .models import PantryItem


class DuplicateWarningTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='stocker', password='a-strong-passphrase-928')
        self.client.force_login(self.user)
        self.rice = PantryItem.objects.create(user=self.user, name='Rice', location='pantry')

    def add(self, **extra):
        data = {'name': 'rice', 'location': 'fridge', 'expiration_date': ''}
        data.update(extra)
        return self.client.post(reverse('add_item'), data)

    def test_duplicate_warns_and_does_not_save(self):
        r = self.add()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['form'].duplicate, self.rice)
        self.assertContains(r, 'is already in your pantry')
        self.assertEqual(PantryItem.objects.count(), 1)

    def test_confirm_saves_second_item(self):
        r = self.add(confirm_duplicate='1')
        self.assertRedirects(r, reverse('home'), fetch_redirect_response=False)
        self.assertEqual(PantryItem.objects.count(), 2)

    def test_plural_and_spacing_count_as_duplicate(self):
        PantryItem.objects.create(user=self.user, name='black beans')
        r = self.add(name='Black   Bean')
        self.assertIsNotNone(r.context['form'].duplicate)

    def test_other_users_items_do_not_count(self):
        other = User.objects.create_user(username='neighbor', password='another-passphrase-283')
        PantryItem.objects.create(user=other, name='eggs')
        r = self.add(name='eggs')
        self.assertRedirects(r, reverse('home'), fetch_redirect_response=False)

    def test_new_ingredient_saves_without_warning(self):
        r = self.add(name='eggs')
        self.assertRedirects(r, reverse('home'), fetch_redirect_response=False)

    def test_editing_same_item_does_not_warn(self):
        r = self.client.post(reverse('edit_item', args=[self.rice.pk]),
                             {'name': 'Rice', 'location': 'freezer', 'expiration_date': ''})
        self.assertRedirects(r, reverse('home'), fetch_redirect_response=False)

    def test_renaming_to_existing_ingredient_warns(self):
        item = PantryItem.objects.create(user=self.user, name='chocolate')
        r = self.client.post(reverse('edit_item', args=[item.pk]),
                             {'name': 'rice', 'location': 'pantry', 'expiration_date': ''})
        self.assertIsNotNone(r.context['form'].duplicate)
        item.refresh_from_db()
        self.assertEqual(item.name, 'chocolate')

    def test_using_a_suggestion_that_is_a_duplicate_warns(self):
        PantryItem.objects.create(user=self.user, name='spinach')
        r = self.add(name='spinch', use_suggestion='spinach')
        self.assertIsNotNone(r.context['form'].duplicate)
        self.assertContains(r, 'value="spinach"')