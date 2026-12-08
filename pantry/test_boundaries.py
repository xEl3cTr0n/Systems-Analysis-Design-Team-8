"""Milan's boundary tests (milan.py branch), ported to the Deliverable 3 schema."""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Ingredient, PantryItem

RECIPE = 'Spinach egg rice bowl'  # 15-minute curated recipe
TIME_ERROR = 'Enter a whole number'


class TimeFilterBoundaryTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='timer', password='a-strong-passphrase-928')
        self.client.force_login(self.user)
        for name in ['Eggs', 'Rice', 'Spinach']:
            PantryItem.objects.create(user=self.user, display_name=name, ingredient=Ingredient.resolve(name))

    def get_home(self, time):
        return self.client.get(reverse('home'), {'time': time})

    def test_blank_time_shows_matches_without_error(self):
        r = self.get_home('')
        self.assertContains(r, RECIPE)
        self.assertEqual(r.context['time_error'], '')

    def test_whitespace_only_is_treated_as_blank(self):
        r = self.get_home('   ')
        self.assertContains(r, RECIPE)
        self.assertEqual(r.context['time_error'], '')

    def test_exact_cook_time_is_included(self):
        self.assertContains(self.get_home('15'), RECIPE)

    def test_one_minute_below_cook_time_is_excluded(self):
        r = self.get_home('14')
        self.assertNotContains(r, RECIPE)
        self.assertEqual(r.context['time_error'], '')

    def test_surrounding_spaces_are_trimmed(self):
        r = self.get_home(' 15 ')
        self.assertContains(r, RECIPE)
        self.assertEqual(r.context['time_error'], '')

    def test_one_and_120_are_the_valid_limits(self):
        for value in ['1', '120']:
            with self.subTest(value=value):
                self.assertEqual(self.get_home(value).context['time_error'], '')

    def test_invalid_values_show_error_and_no_recipes(self):
        for value in ['0', '00', '-1', '1.5', 'abc', '15 min', '１５', '121', '9' * 4500]:
            with self.subTest(value=value):
                r = self.get_home(value)
                self.assertContains(r, TIME_ERROR)
                self.assertEqual(r.context['matches'], [])


class DateLabelBoundaryTests(TestCase):
    def test_today_counts_as_use_soon(self):
        user = User.objects.create_user(username='dater', password='a-strong-passphrase-928')
        item = PantryItem(user=user, display_name='Milk', expiration_date=timezone.localdate())
        self.assertTrue(item.date_label.startswith('Use soon'))
        self.assertTrue(item.use_soon)
