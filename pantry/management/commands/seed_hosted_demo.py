import os

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = 'Create the shared hosted account once using its server-side password.'

    def handle(self, *args, **options):
        if not settings.SHARED_DEMO:
            raise CommandError('This command is for the hosted demo.')
        password = os.environ.get('PANTRYPAL_DEMO_PASSWORD')
        if not password:
            raise CommandError('Set PANTRYPAL_DEMO_PASSWORD in the deployment environment.')
        _, created = get_user_model().objects.get_or_create(
            username='pantrydemo', defaults={'password': make_password(password)}
        )
        self.stdout.write('Created shared demo account.' if created else 'Shared demo account exists.')
