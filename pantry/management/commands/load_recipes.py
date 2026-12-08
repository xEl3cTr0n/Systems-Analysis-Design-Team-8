from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from pantry.catalog import CATALOG_PATH, CatalogError, load_catalog, read_catalog
from pantry.models import Ingredient, Recipe, RecipeIngredient


class Command(BaseCommand):
    help = 'Load or update the curated recipe catalog from a JSON file (default: pantry/data/curated_recipes.json).'

    def add_arguments(self, parser):
        parser.add_argument('path', nargs='?', default=str(CATALOG_PATH))

    def handle(self, *args, path, **options):
        try:
            data = read_catalog(path)
            with transaction.atomic():
                created, updated, archived = load_catalog(Ingredient, Recipe, RecipeIngredient, data)
        except (OSError, ValueError, CatalogError) as exc:
            raise CommandError(f'Catalog not loaded: {exc}') from exc
        self.stdout.write(self.style.SUCCESS(
            f'Curated recipes: {created} created, {updated} updated, {archived} archived.'
        ))
