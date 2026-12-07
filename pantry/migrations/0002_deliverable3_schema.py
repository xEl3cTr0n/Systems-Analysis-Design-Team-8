"""Move the first prototype schema onto the Deliverable 3 ERD.

Existing data is kept: each pantry item is linked to a catalog ingredient,
and the old comma-separated exclusions become INGREDIENT_EXCLUSION rows.
"""
import django.db.models.deletion
import django.db.models.functions.text
import django.db.models.lookups
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


def _norm(value):
    return ' '.join((value or '').split()).casefold()


def _resolve(Ingredient, raw):
    name = _norm(raw)[:100]
    return Ingredient.objects.get_or_create(name=name)[0] if name else None


def link_items_to_catalog(apps, schema_editor):
    Ingredient = apps.get_model('pantry', 'Ingredient')
    PantryItem = apps.get_model('pantry', 'PantryItem')
    for item in PantryItem.objects.all():
        cleaned = ' '.join(item.display_name.split()) or 'Unnamed item'
        item.display_name = cleaned
        item.ingredient = _resolve(Ingredient, cleaned)
        item.save(update_fields=['display_name', 'ingredient'])


def move_exclusions(apps, schema_editor):
    Ingredient = apps.get_model('pantry', 'Ingredient')
    Preference = apps.get_model('pantry', 'Preference')
    IngredientExclusion = apps.get_model('pantry', 'IngredientExclusion')
    for preference in Preference.objects.all():
        for part in preference.exclusions.split(','):
            ingredient = _resolve(Ingredient, part)
            if ingredient:
                IngredientExclusion.objects.get_or_create(user_id=preference.user_id, ingredient=ingredient)


def not_blank(field):
    return django.db.models.lookups.GreaterThan(
        django.db.models.functions.text.Length(django.db.models.functions.text.Trim(field)), 0
    )


class Migration(migrations.Migration):

    dependencies = [
        ('pantry', '0001_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='Ingredient',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=100, unique=True)),
                ('category', models.CharField(blank=True, default='', max_length=50)),
            ],
            options={'ordering': ['name']},
        ),
        # PANTRY_ITEM: rename to the data-dictionary column names.
        migrations.RenameField('pantryitem', 'name', 'display_name'),
        migrations.RenameField('pantryitem', 'location', 'storage_location'),
        migrations.AlterField(
            model_name='pantryitem',
            name='added_at',
            field=models.DateTimeField(default=django.utils.timezone.now),
        ),
        migrations.AddField(
            model_name='pantryitem',
            name='request_id',
            field=models.UUIDField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name='pantryitem',
            name='ingredient',
            field=models.ForeignKey(
                null=True, on_delete=django.db.models.deletion.RESTRICT,
                related_name='pantry_items', to='pantry.ingredient',
            ),
        ),
        migrations.RunPython(link_items_to_catalog, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='pantryitem',
            name='ingredient',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.RESTRICT, related_name='pantry_items', to='pantry.ingredient',
            ),
        ),
        migrations.CreateModel(
            name='Recipe',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('title', models.CharField(max_length=150)),
                ('est_cook_minutes', models.PositiveSmallIntegerField()),
                ('effort_level', models.CharField(
                    blank=True, null=True, max_length=10,
                    choices=[('low', 'Low effort'), ('medium', 'Medium effort'), ('high', 'High effort')],
                )),
                ('cleanup_level', models.CharField(
                    blank=True, null=True, max_length=10,
                    choices=[('minimal', 'Minimal cleanup'), ('moderate', 'Moderate cleanup'), ('heavy', 'Heavy cleanup')],
                )),
                ('instructions', models.TextField(help_text='One step per line.')),
                ('source_type', models.CharField(
                    choices=[('curated', 'Curated'), ('ai', 'AI-generated')], default='curated', max_length=10,
                )),
                ('is_archived', models.BooleanField(
                    default=False, help_text='Retire a recipe by archiving rather than deleting it.',
                )),
            ],
            options={'ordering': ['est_cook_minutes', 'title']},
        ),
        migrations.CreateModel(
            name='RecipeIngredient',
            fields=[
                ('pk', models.CompositePrimaryKey(
                    'recipe_id', 'ingredient_id', blank=True, editable=False, primary_key=True, serialize=False,
                )),
                ('recipe', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name='lines', to='pantry.recipe',
                )),
                ('ingredient', models.ForeignKey(
                    on_delete=django.db.models.deletion.RESTRICT, related_name='recipe_lines', to='pantry.ingredient',
                )),
                ('is_required', models.BooleanField(default=True)),
            ],
        ),
        migrations.AddField(
            model_name='recipe',
            name='ingredients',
            field=models.ManyToManyField(related_name='recipes', through='pantry.RecipeIngredient', to='pantry.ingredient'),
        ),
        migrations.CreateModel(
            name='IngredientExclusion',
            fields=[
                ('pk', models.CompositePrimaryKey(
                    'user_id', 'ingredient_id', blank=True, editable=False, primary_key=True, serialize=False,
                )),
                ('user', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name='exclusions', to=settings.AUTH_USER_MODEL,
                )),
                ('ingredient', models.ForeignKey(
                    on_delete=django.db.models.deletion.RESTRICT, related_name='exclusions', to='pantry.ingredient',
                )),
                ('saved_at', models.DateTimeField(default=django.utils.timezone.now)),
            ],
        ),
        migrations.CreateModel(
            name='ConsentRecord',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('purpose', models.CharField(
                    max_length=20,
                    choices=[('image_processing', 'Image processing'), ('recipe_generation', 'Recipe generation')],
                )),
                ('granted_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('withdrawn_at', models.DateTimeField(blank=True, null=True)),
                ('user', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name='consents', to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={'ordering': ['-granted_at', '-id']},
        ),
        migrations.RunPython(move_exclusions, migrations.RunPython.noop),
        migrations.DeleteModel(name='Preference'),
        # Constraints from the data dictionary.
        migrations.AddConstraint(
            model_name='ingredient',
            constraint=models.CheckConstraint(condition=not_blank('name'), name='ingredient_name_not_blank'),
        ),
        migrations.AddConstraint(
            model_name='pantryitem',
            constraint=models.UniqueConstraint(fields=('user', 'request_id'), name='pantry_item_unique_request'),
        ),
        migrations.AddConstraint(
            model_name='pantryitem',
            constraint=models.CheckConstraint(condition=not_blank('display_name'), name='pantry_item_name_not_blank'),
        ),
        migrations.AddConstraint(
            model_name='pantryitem',
            constraint=models.CheckConstraint(
                condition=models.Q(storage_location__in=['fridge', 'freezer', 'pantry']),
                name='pantry_item_storage_location_valid',
            ),
        ),
        migrations.AddConstraint(
            model_name='recipe',
            constraint=models.CheckConstraint(condition=not_blank('title'), name='recipe_title_not_blank'),
        ),
        migrations.AddConstraint(
            model_name='recipe',
            constraint=models.CheckConstraint(condition=not_blank('instructions'), name='recipe_instructions_not_blank'),
        ),
        migrations.AddConstraint(
            model_name='recipe',
            constraint=models.CheckConstraint(
                condition=models.Q(est_cook_minutes__gte=1, est_cook_minutes__lte=120), name='recipe_minutes_in_range',
            ),
        ),
        migrations.AddConstraint(
            model_name='recipe',
            constraint=models.CheckConstraint(
                condition=models.Q(effort_level__isnull=True) | models.Q(effort_level__in=['low', 'medium', 'high']),
                name='recipe_effort_level_valid',
            ),
        ),
        migrations.AddConstraint(
            model_name='recipe',
            constraint=models.CheckConstraint(
                condition=models.Q(cleanup_level__isnull=True)
                | models.Q(cleanup_level__in=['minimal', 'moderate', 'heavy']),
                name='recipe_cleanup_level_valid',
            ),
        ),
        migrations.AddConstraint(
            model_name='recipe',
            constraint=models.CheckConstraint(
                condition=models.Q(source_type__in=['curated', 'ai']), name='recipe_source_type_valid',
            ),
        ),
        migrations.AddConstraint(
            model_name='consentrecord',
            constraint=models.CheckConstraint(
                condition=models.Q(purpose__in=['image_processing', 'recipe_generation']), name='consent_purpose_valid',
            ),
        ),
        migrations.AddConstraint(
            model_name='consentrecord',
            constraint=models.UniqueConstraint(
                condition=models.Q(withdrawn_at__isnull=True), fields=('user', 'purpose'), name='consent_one_active',
            ),
        ),
    ]
