from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import DatabaseError
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .models import ConsentRecord, Ingredient, PantryItem, RecipeDelivery, SavedRecipe


@override_settings(SHARED_DEMO=True, PANTRYPAL_AI_PROVIDER='demo')
class TeamFeatureTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.sender = User.objects.create_user('sender')
        cls.recipient = User.objects.create_user('recipient')
        cls.third = User.objects.create_user('third')

    def setUp(self):
        self.client.force_login(self.sender)

    def test_hosted_join_requires_invite_and_supports_private_accounts(self):
        join = self.client.get(reverse('team_invite')).context['invite_url']
        guest = Client()
        self.assertEqual(guest.get(reverse('signup')).status_code, 403)
        self.assertEqual(guest.get(join.replace('/join/', '/join/bad')).status_code, 403)
        password = 'p4ntry!test-new-93'
        self.assertRedirects(guest.post(join, {'username': 'student', 'password1': password,
                                               'password2': password}), reverse('home'))
        self.assertEqual(guest.get(reverse('home')).context['user'].username, 'student')

    def test_live_fragments_are_personal_and_update_on_add_edit_and_remove(self):
        url = reverse('home')
        def version():
            return self.client.get(url).context['pantry_version']
        def poll(v):
            return self.client.get(url, HTTP_X_PANTRY_VERSION=v)
        first = version()
        PantryItem.objects.create(user=self.third, display_name='private', ingredient=Ingredient.resolve('private'))
        self.assertEqual(poll(first).status_code, 204)
        item = PantryItem.objects.create(user=self.sender, display_name='rice', ingredient=Ingredient.resolve('rice'))
        changed = poll(first).json()
        self.assertEqual(changed['owner'], self.sender.pk)
        self.assertIn('rice', changed['fragments']['pantry_items'])
        self.assertNotIn('private', changed['fragments']['pantry_items'])
        item.storage_location = 'freezer'
        item.save()
        edited = poll(changed['version']).json()
        self.assertIn('Freezer', edited['fragments']['pantry_items'])
        item.delete()
        self.assertNotIn('Edit rice', poll(edited['version']).json()['fragments']['pantry_items'])

    def test_poll_fails_closed_when_exclusions_cannot_be_checked(self):
        with patch('pantry.views.blocked_ingredient_ids', side_effect=DatabaseError), self.assertLogs('pantry'):
            response = self.client.get(reverse('home'), HTTP_X_PANTRY_VERSION='outdated')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['owner'], self.sender.pk)
        self.assertIn('Could not apply ingredient exclusions', response.json()['error'])
        self.assertNotIn('fragments', response.json())
        self.assertIn('no-store', response['Cache-Control'])

    def test_hosted_recipe_box_suggests_active_teammates(self):
        SavedRecipe.remember(self.sender, [{'title': 'My meal'}])
        User.objects.filter(pk=self.third.pk).update(is_active=False)
        response = self.client.get(reverse('recipe_box'))
        self.assertContains(response, 'Send recipe')
        self.assertContains(response, 'list="teammates"')
        self.assertContains(response, f'<option value="{self.recipient.username}">')
        self.assertNotContains(response, f'<option value="{self.sender.username}">')
        self.assertNotContains(response, f'<option value="{self.third.username}">')
        self.assertIn('no-store', response['Cache-Control'])

    def test_generation_and_assistant_history_survives_new_session(self):
        ConsentRecord.grant(self.sender, ConsentRecord.RECIPE_GENERATION)
        PantryItem.objects.create(user=self.sender, display_name='rice', ingredient=Ingredient.resolve('rice'))
        PantryItem.objects.create(user=self.sender, display_name='eggs', ingredient=Ingredient.resolve('eggs'))
        self.client.post(reverse('generate_recipe'), {'mode': 'have'})
        self.client.post(reverse('chef'), {'mode': 'have', 'source': 'create', 'message': 'I have eggs and rice'})
        self.client.logout()
        self.client.force_login(self.sender)
        history = self.client.get(reverse('recipe_box')).context['history']
        self.assertEqual(len(history), 2)
        self.assertTrue(all(r.data['ingredients'] and r.data['steps'] for r in history))

    def test_shared_snapshot_survives_rollover_and_is_private(self):
        SavedRecipe.remember(self.sender, [{'title': 'First meal'}])
        recipe = SavedRecipe.objects.get(owner=self.sender)
        share = reverse('share_recipe', args=[recipe.pk])
        self.client.post(share, {'recipient': self.sender.username})
        self.assertFalse(RecipeDelivery.objects.exists())
        for _ in range(2):
            self.client.post(share, {'recipient': self.recipient.username, 'message': 'ignore this'})
        self.assertEqual(RecipeDelivery.objects.count(), 1)
        self.client.force_login(self.third)
        self.assertEqual(self.client.post(share, {'recipient': self.recipient.username}).status_code, 404)
        self.assertNotContains(self.client.get(reverse('recipe_box')), 'First meal')
        SavedRecipe.remember(self.sender, [{'title': str(n)} for n in range(6)])
        self.assertEqual([r.data['title'] for r in SavedRecipe.objects.filter(owner=self.sender)], list('01234'))
        self.client.force_login(self.recipient)
        box = self.client.get(reverse('recipe_box'))
        self.assertFalse(box.context['history'])
        self.assertContains(box, 'First meal')
        self.assertNotContains(box, 'ignore this')
