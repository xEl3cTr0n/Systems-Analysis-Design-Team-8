from datetime import timedelta
from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
from .models import PantryItem, Preference
from .recipes import matches

class PantryFlowTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='student', password='a-strong-passphrase-928')
        self.other = User.objects.create_user(username='other', password='another-passphrase-283')
        self.client.force_login(self.user)
    def test_pantry_add_edit_cancel_remove_and_isolation(self):
        r = self.client.post(reverse('add_item'), {'name':' Rice ', 'location':'pantry', 'expiration_date':''})
        self.assertRedirects(r, reverse('home'))
        item = PantryItem.objects.get(user=self.user)
        self.assertEqual(item.name, 'Rice')
        self.client.post(reverse('edit_item',args=[item.pk]), {'name':'Brown rice','location':'fridge','expiration_date':''})
        item.refresh_from_db()
        self.assertEqual((item.name,item.location),('Brown rice','fridge'))
        self.assertEqual(self.client.get(reverse('remove_item',args=[item.pk])).status_code,200)
        self.assertTrue(PantryItem.objects.filter(pk=item.pk).exists())
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(reverse('remove_item',args=[item.pk])).status_code,404)
        self.assertEqual(self.client.get(reverse('edit_item',args=[item.pk])).status_code,404)
        self.client.force_login(self.user)
        self.client.post(reverse('remove_item',args=[item.pk]))
        self.assertFalse(PantryItem.objects.filter(pk=item.pk).exists())
    def test_blank_name_and_invalid_date_do_not_save(self):
        for values in [{'name':'   ','location':'pantry','expiration_date':''},{'name':'Rice','location':'pantry','expiration_date':'2026-02-30'}]:
            response = self.client.post(reverse('add_item'),values)
            self.assertEqual(response.status_code,200)
            self.assertTrue(response.context['form'].errors)
        self.assertFalse(PantryItem.objects.exists())
    def test_exclusions_save_cancel_and_clear(self):
        self.client.post(reverse('preferences'),{'exclusions':' milk, eggs '})
        self.assertEqual(Preference.objects.get(user=self.user).exclusions,'milk, eggs')
        self.client.get(reverse('preferences'))
        self.assertEqual(Preference.objects.get(user=self.user).exclusions,'milk, eggs')
        self.client.post(reverse('preferences'),{'exclusions':''})
        self.assertEqual(Preference.objects.get(user=self.user).exclusions,'')
    def test_date_labels(self):
        item=PantryItem(user=self.user,name='Eggs')
        self.assertEqual(item.date_label,'No date entered')
        item.expiration_date=timezone.localdate()-timedelta(days=1)
        self.assertEqual(item.date_label,'Entered date has passed')
        item.expiration_date=timezone.localdate()+timedelta(days=3)
        self.assertEqual(item.date_label,'Use soon')
        item.expiration_date=timezone.localdate()+timedelta(days=4)
        self.assertEqual(item.date_label,'Date entered')
    def test_recipe_filters_and_invalid_time(self):
        for name in ['Eggs','Rice','Spinach']:
            PantryItem.objects.create(user=self.user,name=name)
        response=self.client.get(reverse('home'),{'time':'15'})
        self.assertContains(response,'Spinach egg rice bowl')
        self.assertNotContains(self.client.get(reverse('home'),{'time':'14'}),'Spinach egg rice bowl')
        self.client.post(reverse('preferences'),{'exclusions':'eggs'})
        self.assertNotContains(self.client.get(reverse('home')),'Spinach egg rice bowl')
        response=self.client.get(reverse('home'),{'time':'0'})
        self.assertContains(response,'Enter a whole number')
        self.assertEqual(response.context['recipes'],[])
    def test_authentication_required(self):
        client=Client()
        self.assertEqual(client.get(reverse('home')).status_code,302)
        self.assertEqual(client.post(reverse('add_item'),{'name':'Rice','location':'pantry'}).status_code,302)
    def test_signup_creates_private_account(self):
        self.client.logout()
        response=self.client.post(reverse('signup'),{'username':'newstudent','email':'new@example.com','password1':'Lemon-tree-river-403','password2':'Lemon-tree-river-403'})
        self.assertRedirects(response,reverse('home'))
        self.assertTrue(Preference.objects.filter(user__username='newstudent').exists())
    def test_account_deletion_requires_password_and_removes_data(self):
        PantryItem.objects.create(user=self.user,name='Rice')
        Preference.objects.create(user=self.user,exclusions='milk')
        response = self.client.post(reverse('delete_account'),{'password':'wrong'})
        self.assertContains(response,'Password was not correct')
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())
        response = self.client.post(reverse('delete_account'),{'password':'a-strong-passphrase-928'})
        self.assertRedirects(response,reverse('login'))
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())
        self.assertFalse(PantryItem.objects.filter(user=self.user).exists())
        self.assertFalse(Preference.objects.filter(user=self.user).exists())
