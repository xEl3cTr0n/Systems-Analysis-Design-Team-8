"""Seed a predictable account in local development databases only."""
from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.db import migrations


def create_demo_account(apps, schema_editor):
    if not settings.DEBUG:
        return
    user_model = apps.get_model('auth', 'User')
    db = schema_editor.connection.alias
    if user_model.objects.using(db).filter(username='pantrydemo').exists():
        return
    user_model.objects.using(db).create(
        username='pantrydemo',
        email='pantrydemo@example.com',
        password=make_password('Green-Cooking-42!'),
        is_active=True,
        is_staff=False,
        is_superuser=False,
    )


class Migration(migrations.Migration):
    dependencies = [('pantry', '0003_seed_curated_recipes')]
    operations = [migrations.RunPython(create_demo_account, migrations.RunPython.noop)]
