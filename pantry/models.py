"""PantryPal data model, following the Deliverable 3 ERD and data dictionary.

USER is Django's built-in auth user (user_id, email, username as the display
name, date_joined as created_at). The other entities map one-to-one onto the
ERD: INGREDIENT, PANTRY_ITEM, RECIPE, RECIPE_INGREDIENT,
INGREDIENT_EXCLUSION and CONSENT_RECORD.

Derived attributes (use-soon status, date labels, missing ingredients,
recommendation rank, consent is-active) are computed, never stored.
"""
import uuid

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import models, transaction
from django.db.models import Q
from django.db.models.functions import Length, Trim
from django.db.models.lookups import GreaterThan
from django.utils import timezone

from .matching import ingredient_key

USE_SOON_DAYS = 3  # D2: "use soon" is today through three days ahead.


def normalize_name(value):
    """Catalog form of a food name: trimmed, single-spaced, case-folded."""
    return ' '.join((value or '').split()).casefold()


def _not_blank(field):
    return GreaterThan(Length(Trim(field)), 0)


class Ingredient(models.Model):
    """A normalized food name in the shared catalog."""

    name = models.CharField(max_length=100, unique=True)
    category = models.CharField(max_length=50, blank=True, default='')

    class Meta:
        ordering = ['name']
        constraints = [
            models.CheckConstraint(condition=_not_blank('name'), name='ingredient_name_not_blank'),
        ]

    def __str__(self):
        return self.name

    @classmethod
    def curated(cls):
        """Team-seeded catalog names: safe to show to every user."""
        return cls.objects.filter(Q(category__gt='') | Q(recipe_lines__isnull=False)).distinct()

    @classmethod
    def find(cls, raw_name):
        """Return the catalog ingredient for a name, or None. Never creates.

        Exact name first, then a name with the same matching key (case,
        spacing and plural differences, see pantry.matching). Curated
        names win over names other users added.
        """
        name = normalize_name(raw_name)
        if not name:
            return None
        match = cls.objects.filter(name=name).first()
        if match:
            return match
        key = ingredient_key(name)
        candidates = [i for i in cls.objects.all() if ingredient_key(i.name) == key]
        if not candidates:
            return None
        curated = set(cls.curated().filter(id__in=[c.id for c in candidates]).values_list('id', flat=True))
        return sorted(candidates, key=lambda i: (i.id not in curated, i.name))[0]

    @classmethod
    def standard_label(cls, raw_name):
        """Curated catalog name for a name differing only by case, spacing or plural."""
        found = cls.find(raw_name)
        if found and cls.curated().filter(id=found.id).exists():
            return found.name
        return None

    @classmethod
    def resolve(cls, raw_name):
        """Return the catalog ingredient for a name, creating it if it is new."""
        found = cls.find(raw_name)
        if found:
            return found
        name = normalize_name(raw_name)
        if not name:
            raise ValueError('Ingredient name is required.')
        return cls.objects.get_or_create(name=name)[0]


class PantryItem(models.Model):
    """One saved, user-confirmed food record in a student's inventory."""

    LOCATIONS = [('pantry', 'Pantry'), ('fridge', 'Fridge'), ('freezer', 'Freezer')]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    ingredient = models.ForeignKey(Ingredient, on_delete=models.RESTRICT, related_name='pantry_items')
    display_name = models.CharField(max_length=100)
    storage_location = models.CharField(max_length=10, choices=LOCATIONS, default='pantry')
    expiration_date = models.DateField(null=True, blank=True)
    added_at = models.DateTimeField(default=timezone.now)
    # SD-02: one ID per confirmation step makes a repeated Confirm safe.
    request_id = models.UUIDField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ['-added_at', '-id']
        constraints = [
            models.UniqueConstraint(fields=['user', 'request_id'], name='pantry_item_unique_request'),
            models.CheckConstraint(condition=_not_blank('display_name'), name='pantry_item_name_not_blank'),
            models.CheckConstraint(
                condition=Q(storage_location__in=['fridge', 'freezer', 'pantry']),
                name='pantry_item_storage_location_valid',
            ),
        ]

    def __str__(self):
        return self.display_name

    @property
    def days_left(self):
        if not self.expiration_date:
            return None
        return (self.expiration_date - timezone.localdate()).days

    @property
    def use_soon(self):
        days = self.days_left
        return days is not None and 0 <= days <= USE_SOON_DAYS

    @property
    def date_label(self):
        days = self.days_left
        if days is None:
            return 'No date entered'
        if days < 0:
            return 'Entered date has passed'
        if days == 0:
            return 'Use soon · today'
        if days <= USE_SOON_DAYS:
            return 'Use soon'
        return 'Date entered'


class Recipe(models.Model):
    """A meal with a title, estimated time, effort, cleanup and instructions."""

    EFFORT_LEVELS = [('low', 'Low effort'), ('medium', 'Medium effort'), ('high', 'High effort')]
    CLEANUP_LEVELS = [('minimal', 'Minimal cleanup'), ('moderate', 'Moderate cleanup'), ('heavy', 'Heavy cleanup')]
    SOURCES = [('curated', 'Curated'), ('ai', 'AI-generated')]
    MIN_MINUTES, MAX_MINUTES = 1, 120  # Proposed D2 FR-04 range, not yet approved.

    title = models.CharField(max_length=150)
    est_cook_minutes = models.PositiveSmallIntegerField()
    effort_level = models.CharField(max_length=10, choices=EFFORT_LEVELS, null=True, blank=True)
    cleanup_level = models.CharField(max_length=10, choices=CLEANUP_LEVELS, null=True, blank=True)
    instructions = models.TextField(help_text='One step per line.')
    source_type = models.CharField(max_length=10, choices=SOURCES, default='curated')
    is_archived = models.BooleanField(default=False, help_text='Retire a recipe by archiving rather than deleting it.')
    ingredients = models.ManyToManyField(Ingredient, through='RecipeIngredient', related_name='recipes')

    class Meta:
        ordering = ['est_cook_minutes', 'title']
        constraints = [
            models.CheckConstraint(condition=_not_blank('title'), name='recipe_title_not_blank'),
            models.CheckConstraint(condition=_not_blank('instructions'), name='recipe_instructions_not_blank'),
            models.CheckConstraint(
                condition=Q(est_cook_minutes__gte=1, est_cook_minutes__lte=120),
                name='recipe_minutes_in_range',
            ),
            models.CheckConstraint(
                condition=Q(effort_level__isnull=True) | Q(effort_level__in=['low', 'medium', 'high']),
                name='recipe_effort_level_valid',
            ),
            models.CheckConstraint(
                condition=Q(cleanup_level__isnull=True) | Q(cleanup_level__in=['minimal', 'moderate', 'heavy']),
                name='recipe_cleanup_level_valid',
            ),
            models.CheckConstraint(condition=Q(source_type__in=['curated', 'ai']), name='recipe_source_type_valid'),
        ]

    def __str__(self):
        return self.title

    @property
    def steps(self):
        return [line.strip() for line in self.instructions.splitlines() if line.strip()]


class RecipeIngredient(models.Model):
    """One ingredient used by one recipe (natural composite key)."""

    pk = models.CompositePrimaryKey('recipe_id', 'ingredient_id')
    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE, related_name='lines')
    ingredient = models.ForeignKey(Ingredient, on_delete=models.RESTRICT, related_name='recipe_lines')
    is_required = models.BooleanField(default=True)

    def __str__(self):
        return f'{self.recipe} · {self.ingredient}'


class IngredientExclusion(models.Model):
    """An ingredient a user has chosen to avoid (natural composite key)."""

    pk = models.CompositePrimaryKey('user_id', 'ingredient_id')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='exclusions')
    ingredient = models.ForeignKey(Ingredient, on_delete=models.RESTRICT, related_name='exclusions')
    saved_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return f'{self.user} avoids {self.ingredient}'


class ConsentRecord(models.Model):
    """A user granted or withdrew permission to send data to an AI provider."""

    IMAGE_PROCESSING = 'image_processing'
    RECIPE_GENERATION = 'recipe_generation'
    PURPOSES = [(IMAGE_PROCESSING, 'Image processing'), (RECIPE_GENERATION, 'Recipe generation')]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='consents')
    purpose = models.CharField(max_length=20, choices=PURPOSES)
    provider = models.CharField(max_length=20, default='')
    granted_at = models.DateTimeField(default=timezone.now)
    withdrawn_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-granted_at', '-id']
        constraints = [
            models.CheckConstraint(
                condition=Q(purpose__in=['image_processing', 'recipe_generation']),
                name='consent_purpose_valid',
            ),
            # At most one active grant per user and purpose.
            models.UniqueConstraint(
                fields=['user', 'purpose'], condition=Q(withdrawn_at__isnull=True), name='consent_one_active',
            ),
        ]

    @property
    def is_active(self):
        return self.granted_at is not None and self.withdrawn_at is None

    @classmethod
    def active_for(cls, user, purpose):
        return cls.objects.filter(user=user, purpose=purpose, provider=settings.PANTRYPAL_AI_PROVIDER,
                                  withdrawn_at__isnull=True).exists()

    @classmethod
    def grant(cls, user, purpose):
        provider = settings.PANTRYPAL_AI_PROVIDER
        with transaction.atomic():
            active = cls.objects.filter(user=user, purpose=purpose, withdrawn_at__isnull=True)
            active.exclude(provider=provider).update(withdrawn_at=timezone.now())
            return active.get_or_create(provider=provider, user=user, purpose=purpose)[0]

    @classmethod
    def withdraw(cls, user, purpose):
        return cls.objects.filter(user=user, purpose=purpose, withdrawn_at__isnull=True).update(
            withdrawn_at=timezone.now()
        )


def new_request_id():
    return uuid.uuid4()


class SavedRecipe(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    data = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-id']

    @classmethod
    @transaction.atomic
    def remember(cls, owner, recipes):
        if not recipes:
            return
        # Serialize pruning for simultaneous generations on different devices.
        get_user_model().objects.select_for_update().get(pk=owner.pk)
        cls.objects.bulk_create([cls(owner=owner, data=recipe) for recipe in reversed(recipes)])
        history = cls.objects.filter(owner=owner)
        cutoff = list(history.values_list('pk', flat=True)[4:5])
        if cutoff:
            history.filter(pk__lt=cutoff[0]).delete()


class RecipeDelivery(models.Model):
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='sent_recipes')
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='received_recipes')
    # The sender's rolling history may be pruned. The recipient keeps this copy.
    original_recipe_id = models.PositiveBigIntegerField()
    data = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-id']
        constraints = [
            models.UniqueConstraint(fields=['original_recipe_id', 'recipient'], name='recipe_sent_once_to_recipient'),
        ]
