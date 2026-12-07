from datetime import timedelta
from django.conf import settings
from django.db import models
from django.utils import timezone

class PantryItem(models.Model):
    LOCATIONS = [('pantry','Pantry'),('fridge','Fridge'),('freezer','Freezer')]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField(max_length=100)
    location = models.CharField(max_length=10, choices=LOCATIONS, default='pantry')
    expiration_date = models.DateField(null=True, blank=True)
    added_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ['-added_at', '-id']
    @property
    def date_label(self):
        if not self.expiration_date:
            return 'No date entered'
        days = (self.expiration_date - timezone.localdate()).days
        if days < 0:
            return 'Entered date has passed'
        if days <= 3:
            return 'Use soon' if days else 'Use soon · today'
        return 'Date entered'

class Preference(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    exclusions = models.TextField(blank=True, default='')
