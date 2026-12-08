"""Create a predictable account for disposable, local development databases."""
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = 'Create the local-only pantrydemo account if it does not already exist.'

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError('The demo account can only be created with DEBUG enabled.')
        user_model = get_user_model()
        if user_model.objects.filter(username='pantrydemo').exists():
            self.stdout.write('pantrydemo already exists; its password and data were not changed.')
            return
        user_model.objects.create_user(
            username='pantrydemo', email='pantrydemo@example.com', password='Green-Cooking-42!'
        )
        self.stdout.write(self.style.SUCCESS('Created the local demo account pantrydemo.'))
