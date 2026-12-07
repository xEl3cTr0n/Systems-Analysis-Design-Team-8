from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User

from .models import PantryItem, Recipe

MAX_EXCLUSIONS = 50
TIME_ERROR = (
    f'Enter a whole number of minutes from {Recipe.MIN_MINUTES} to {Recipe.MAX_MINUTES}, or clear the time filter.'
)


def parse_time_limit(raw):
    """Validate the optional cooking-time limit. Returns (minutes or None, error)."""
    raw = (raw or '').strip()
    if not raw:
        return None, ''
    if not (raw.isascii() and raw.isdigit()) or not Recipe.MIN_MINUTES <= int(raw) <= Recipe.MAX_MINUTES:
        return None, TIME_ERROR
    return int(raw), ''


class SignUpForm(UserCreationForm):
    email = forms.EmailField(required=True)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ('username', 'email')

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('An account already uses this email.')
        return email


class ItemForm(forms.ModelForm):
    """Manual entry, scan confirmation and edit share this form."""

    request_id = forms.UUIDField(required=False, widget=forms.HiddenInput)

    class Meta:
        model = PantryItem
        fields = ('display_name', 'storage_location', 'expiration_date')
        error_messages = {'display_name': {'required': 'Ingredient name is required.'}}
        labels = {'display_name': 'Ingredient', 'storage_location': 'Store in', 'expiration_date': 'Date (optional)'}
        widgets = {
            'display_name': forms.TextInput(attrs={
                'placeholder': 'e.g. chickpeas', 'autocomplete': 'off', 'list': 'ingredient-catalog',
            }),
            'expiration_date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
        }

    def __init__(self, *args, with_request_id=True, **kwargs):
        super().__init__(*args, **kwargs)
        if not with_request_id:
            del self.fields['request_id']

    def clean_display_name(self):
        value = ' '.join(self.cleaned_data['display_name'].split())
        if not value:
            raise forms.ValidationError('Ingredient name is required.')
        return value


class ExclusionForm(forms.Form):
    exclusions = forms.CharField(
        required=False,
        label='Ingredients to leave out',
        widget=forms.TextInput(attrs={'placeholder': 'e.g. onions, milk', 'list': 'ingredient-catalog'}),
        help_text='Separate ingredients with commas. Leave empty to clear.',
    )

    def clean_exclusions(self):
        parts = [' '.join(s.split()) for s in self.cleaned_data['exclusions'].split(',')]
        parts = list(dict.fromkeys(p for p in parts if p))
        if len(parts) > MAX_EXCLUSIONS or any(len(part) > 100 for part in parts):
            raise forms.ValidationError(f'Use up to {MAX_EXCLUSIONS} ingredient names, each 100 characters or fewer.')
        return parts


class ScanForm(forms.Form):
    photo = forms.FileField(
        label='Photo of one food item',
        widget=forms.ClearableFileInput(attrs={'accept': 'image/jpeg,image/png,image/gif,image/webp', 'capture': 'environment'}),
    )
