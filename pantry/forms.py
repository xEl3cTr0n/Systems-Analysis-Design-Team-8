from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from .models import PantryItem, Preference
from .recipes import ingredient_key, standard_label, suggest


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
    class Meta:
        model = PantryItem
        fields = ('name', 'location', 'expiration_date')
        labels = {'name': 'Ingredient', 'location': 'Store in', 'expiration_date': 'Date (optional)'}
        widgets = {
            'name': forms.TextInput(attrs={'placeholder': 'e.g. chickpeas', 'autocomplete': 'off'}),
            'expiration_date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.suggestion = None
        self.typed_name = ''
        self.duplicate = None
        # "Use suggestion" button: swap the typed name for the suggested label.
        if self.is_bound and self.data.get('use_suggestion'):
            data = self.data.copy()
            data['name'] = self.data['use_suggestion']
            self.data = data

    def clean_name(self):
        value = ' '.join(self.cleaned_data['name'].split())
        if not value:
            raise forms.ValidationError('Ingredient name is required.')
        label = standard_label(value)
        if label and value.casefold() != label:
            return label
        return value

    def find_duplicate(self, name):
        """Another pantry item of this user with the same ingredient, or None."""
        if self.user is None:
            return None
        key = ingredient_key(name)
        others = PantryItem.objects.filter(user=self.user)
        if self.instance.pk:
            others = others.exclude(pk=self.instance.pk)
        return next((item for item in others if ingredient_key(item.name) == key), None)

    def clean(self):
        cleaned = super().clean()
        name = cleaned.get('name')
        # Skip the checks when the name is missing, the user already confirmed,
        # or an edit keeps the same name.
        if not name or self.data.get('confirm_duplicate'):
            return cleaned
        if self.instance.pk and name == self.instance.name:
            return cleaned
        if not self.data.get('keep_as_typed'):
            match = suggest(name)
            if match:
                self.suggestion = match
                self.typed_name = name
                self.add_error('name', f'Did you mean "{match}"?')
                return cleaned
        existing = self.find_duplicate(name)
        if existing:
            self.duplicate = existing
            self.add_error('name', f'"{existing.name}" is already in your '
                                   f'{existing.get_location_display().lower()}. Save another anyway?')
        return cleaned


class PreferenceForm(forms.ModelForm):
    class Meta:
        model = Preference
        fields = ('exclusions',)
        labels = {'exclusions': 'Ingredients to leave out'}
        widgets = {'exclusions': forms.TextInput(attrs={'placeholder': 'e.g. onion, milk'})}

    def clean_exclusions(self):
        parts = [s.strip() for s in self.cleaned_data['exclusions'].split(',') if s.strip()]
        if len(parts) > 50 or any(len(part) > 100 for part in parts):
            raise forms.ValidationError('Use up to 50 ingredient names, each 100 characters or fewer.')
        return ', '.join(parts)