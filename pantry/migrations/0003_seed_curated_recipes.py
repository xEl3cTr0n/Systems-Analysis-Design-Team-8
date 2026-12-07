from django.db import migrations


def seed(apps, schema_editor):
    from pantry.catalog import load_catalog

    load_catalog(
        apps.get_model('pantry', 'Ingredient'),
        apps.get_model('pantry', 'Recipe'),
        apps.get_model('pantry', 'RecipeIngredient'),
    )


class Migration(migrations.Migration):

    dependencies = [('pantry', '0002_deliverable3_schema')]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
