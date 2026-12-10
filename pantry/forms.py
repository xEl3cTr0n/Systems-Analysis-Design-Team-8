from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User

from .chef import MAX_MESSAGE_CHARS, SOURCES
from .matching import ingredient_key, suggest
from .models import Ingredient, PantryItem, Recipe
from .recipes import MODES

MAX_EXCLUSIONS = 50
TIME_ERROR = (
    f'Enter a whole number of minutes from {Recipe.MIN_MINUTES} to {Recipe.MAX_MINUTES}, or clear the time filter.'
)


def parse_time_limit(raw):
    """Validate the optional cooking-time limit. Returns (minutes or None, error)."""
    raw = (raw or '').strip()
    if not raw:
        return None, ''
    raw = raw.lstrip('0') or '0'
    if len(raw) > len(str(Recipe.MAX_MINUTES)) or not (raw.isascii() and raw.isdigit()) or not Recipe.MIN_MINUTES <= int(raw) <= Recipe.MAX_MINUTES:
        return None, TIME_ERROR
    return int(raw), ''


class SignUpForm(UserCreationForm):
    email = forms.EmailField(required=True)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ('username', 'email')

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if email and User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('An account already uses this email.')
        return email


class InvitedSignUpForm(SignUpForm):
    email = forms.EmailField(required=False, label='Email (optional)')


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
            'storage_location': forms.RadioSelect,
            'expiration_date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
        }

    def __init__(self, *args, user=None, with_request_id=True, **kwargs):
        super().__init__(*args, **kwargs)
        if not with_request_id:
            del self.fields['request_id']
        self.user = user
        self.duplicate = None
        self.suggestion = None
        self.typed_name = ''
        # "Use suggestion" button (Milan): swap the typed name for the suggested catalog name.
        if self.is_bound and self.data.get('use_suggestion'):
            data = self.data.copy()
            data['display_name'] = self.data['use_suggestion']
            self.data = data

    def clean_display_name(self):
        value = ' '.join(self.cleaned_data['display_name'].split())
        if not value:
            raise forms.ValidationError('Ingredient name is required.')
        # Differs from a catalog name only by plural or spacing: use the catalog name.
        label = Ingredient.standard_label(value)
        if label and value.casefold() != label:
            return label
        return value

    def clean(self):
        cleaned = super().clean()
        name = cleaned.get('display_name')
        if not name:
            return cleaned
        key = ingredient_key(name)
        if self.instance.pk and key == ingredient_key(self.instance.display_name):
            return cleaned
        # A replay of a completed add goes back through the idempotent save.
        items = PantryItem.objects.filter(user=self.user)
        rid = cleaned.get('request_id')
        if rid and items.filter(request_id=rid).exists():
            return cleaned
        if self.data.get('confirm_duplicate') == name:
            return cleaned
        if not self.data.get('keep_as_typed'):
            match = suggest(name, Ingredient.curated().values_list('name', flat=True))
            if match:
                self.suggestion = match
                self.typed_name = name
                self.add_error('display_name', f'Did you mean "{match}"?')
                return cleaned
        for item in items.exclude(pk=self.instance.pk).only('display_name', 'storage_location'):
            if ingredient_key(item.display_name) == key:
                self.duplicate = name
                self.add_error('display_name', f'"{item.display_name}" is already in your '
                               f'{item.get_storage_location_display().lower()}. Save another entry?')
                break
        return cleaned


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


class ChefForm(forms.Form):
    message = forms.CharField(
        max_length=MAX_MESSAGE_CHARS, strip=True,
        error_messages={'required': 'Type a message, like "I have eggs, rice and spinach".',
                        'max_length': f'Keep messages under {MAX_MESSAGE_CHARS} characters.'},
        widget=forms.Textarea(attrs={
            'rows': 2, 'placeholder': 'e.g. I have chicken, rice and broccoli. Something spicy?',
            'maxlength': MAX_MESSAGE_CHARS,
        }),
    )
    mode = forms.ChoiceField(choices=MODES, initial='have', widget=forms.RadioSelect)
    source = forms.ChoiceField(choices=SOURCES, initial='create', widget=forms.RadioSelect)
    use_pantry = forms.BooleanField(required=False, initial=True, label='Include my saved pantry')
    time = forms.CharField(required=False, label='Time limit (minutes, optional)', widget=forms.NumberInput(attrs={
        'min': Recipe.MIN_MINUTES, 'max': Recipe.MAX_MINUTES, 'step': 1, 'inputmode': 'numeric', 'placeholder': 'Any',
    }))

    def __init__(self, *args, online=True, **kwargs):
        super().__init__(*args, **kwargs)
        if not online:
            self.fields['source'].choices = SOURCES[:1]

    def clean_time(self):
        minutes, error = parse_time_limit(self.cleaned_data.get('time'))
        if error:
            raise forms.ValidationError(error)
        return minutes
