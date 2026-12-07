from datetime import timedelta
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from .models import PantryItem

RECIPE = 'Spinach egg rice bowl'  # 15-minute sample recipe
TIME_ERROR = 'Enter a whole number greater than 0'


class TimeFilterBoundaryTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='timer', password='a-strong-passphrase-928')
        self.client.force_login(self.user)
        for name in ['Eggs', 'Rice', 'Spinach']:
            PantryItem.objects.create(user=self.user, name=name)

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

    def test_one_is_the_minimum_valid_value(self):
        r = self.get_home('1')
        self.assertEqual(r.context['time_error'], '')

    def test_invalid_values_show_error_and_no_recipes(self):
        for value in ['0', '00', '-1', '1.5', 'abc', '15 min', '\uff11\uff15']:
            with self.subTest(value=value):
                r = self.get_home(value)
                self.assertContains(r, TIME_ERROR)
                self.assertEqual(r.context['recipes'], [])


class DateLabelBoundaryTests(TestCase):
    def test_today_counts_as_use_soon(self):
        user = User.objects.create_user(username='dater', password='a-strong-passphrase-928')
        item = PantryItem(user=user, name='Milk', expiration_date=timezone.localdate())
        self.assertTrue(item.date_label.startswith('Use soon'))