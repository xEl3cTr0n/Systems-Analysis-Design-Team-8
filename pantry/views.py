import hashlib
import json
import logging
import uuid
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.db import DatabaseError, IntegrityError, transaction
from django.http import Http404, HttpResponse, JsonResponse
from django.template.loader import render_to_string
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods, require_POST

from . import ai, chef
from .forms import ChefForm, ExclusionForm, InvitedSignUpForm, ItemForm, ScanForm, SignUpForm, parse_time_limit
from .matching import ingredient_key
from .models import ConsentRecord, Ingredient, IngredientExclusion, PantryItem, RecipeDelivery, SavedRecipe
from .recipes import MODE_EXTRA, MODES, blocked_ingredient_ids, exclusion_terms, parse_mode, recommend

log = logging.getLogger('pantry')

PANTRY_LOAD_ERROR = "We couldn't load your pantry. Try again."
EXCLUSIONS_ERROR = 'Could not apply ingredient exclusions. Try again.'
SAVE_ERROR = 'Could not save item. Try again.'
REMOVE_ERROR = 'Could not remove item. Try again.'
EMPTY_PANTRY = 'Add pantry items to generate a recipe.'

CONSENT_COPY = {
    ConsentRecord.RECIPE_GENERATION: {
        'title': 'Generate recipes with AI',
        'sends': ('ingredient names, including exclusions, which ingredients to use soon, your cooking filters, '
                  'and recent messages when you use recipe chat'),
        'never': 'account profile details, calendar dates or storage locations as separate fields',
    },
    ConsentRecord.IMAGE_PROCESSING: {
        'title': 'Scan food photos with AI',
        'sends': 'the one photo you choose for each scan',
        'never': 'account profile details or your pantry list with the photo. PantryPal discards the photo after the scan',
    },
}


# --- helpers -----------------------------------------------------------------

def load_pantry(user):
    """Read the user's pantry with one automatic retry (the read has no side effects)."""
    for attempt in (1, 2):
        try:
            return list(PantryItem.objects.filter(user=user).select_related('ingredient'))
        except DatabaseError:
            log.warning('pantry read failed (attempt %s)', attempt, exc_info=True)
    raise DatabaseError('pantry read failed twice')


def catalog_names(user=None):
    """Names for typing suggestions: the curated catalog plus the user's own items.

    Names other users added are never shown.
    """
    names = set(Ingredient.curated().values_list('name', flat=True))
    if user is not None:
        names.update(PantryItem.objects.filter(user=user).values_list('ingredient__name', flat=True))
    return sorted(names)[:500]


def exclusion_names(user):
    return list(IngredientExclusion.objects.filter(user=user).order_by('ingredient__name')
                .values_list('ingredient__name', flat=True))


def safe_next(request, default):
    target = request.POST.get('next') or request.GET.get('next')
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()},
                                                  require_https=request.is_secure()):
        return target
    return default


def save_confirmed_item(user, form):
    """SD-02: save unless this request ID was already saved. Returns (item, created)."""
    request_id = form.cleaned_data.get('request_id')
    if request_id:
        existing = PantryItem.objects.filter(user=user, request_id=request_id).first()
        if existing:
            return existing, False
    try:
        with transaction.atomic():
            item = form.save(commit=False)
            item.user = user
            item.request_id = request_id
            item.ingredient = Ingredient.resolve(item.display_name)
            item.save()
            return item, True
    except IntegrityError:
        # A concurrent Confirm with the same ID won the race: return its row.
        existing = request_id and PantryItem.objects.filter(user=user, request_id=request_id).first()
        if existing:
            return existing, False
        raise


@never_cache
def item_form_page(request, form, title, scanned=False, status=200):
    names = catalog_names(request.user)
    # Personal names remain limited to catalog_names' existing account scope.
    categories = dict(Ingredient.curated().filter(name__in=names).values_list('name', 'category'))
    entries = [{'name': name, 'category': categories.get(name, '')} for name in names]
    return render(request, 'pantry/item_form.html', {
        'form': form, 'title': title, 'scanned': scanned, 'catalog': names, 'catalog_entries': entries,
    }, status=status)


# --- accounts ------------------------------------------------------------------

@require_http_methods(['GET', 'POST'])
def signup(request, invitation=None):
    if settings.SHARED_DEMO:
        try:
            signing.TimestampSigner(salt='pantry.team-invite').unsign(invitation or '', max_age=7 * 86400)
        except signing.BadSignature:
            return render(request, 'pantry/invite_required.html', status=403)
    if request.user.is_authenticated:
        return redirect('home')
    form_type = InvitedSignUpForm if settings.SHARED_DEMO else SignUpForm
    form = form_type(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        try:
            user = form.save()
        except IntegrityError:
            form.add_error(None, 'Could not create this account. Please try again.')
        else:
            login(request, user)
            return redirect('home')
    return render(request, 'pantry/signup.html', {'form': form})


@login_required
@require_http_methods(['GET', 'POST'])
def delete_account(request):
    if settings.SHARED_DEMO and request.user.username == 'pantrydemo':
        raise Http404
    error = ''
    if request.method == 'POST':
        if not request.user.check_password(request.POST.get('password', '')):
            error = 'Password was not correct. Your account was not deleted.'
        else:
            request.user.delete()
            messages.success(request, 'Your account and its pantry data have been deleted.')
            return redirect('login')
    return render(request, 'pantry/delete_account.html', {'error': error})


# --- pantry --------------------------------------------------------------------

@never_cache
@login_required
def home(request):
    polling = 'X-Pantry-Version' in request.headers
    max_minutes, time_error = parse_time_limit(request.GET.get('time'))
    mode = parse_mode(request.GET.get('mode'))
    context = {
        'time': request.GET.get('time', '').strip(), 'time_error': time_error, 'items': [], 'matches': [],
        'mode': mode, 'modes': MODES, 'excluded': [], 'pantry_error': '', 'exclusion_error': '',
        'ai_enabled': ai.enabled(),
    }
    try:
        items = load_pantry(request.user)
    except DatabaseError:
        if polling:
            return JsonResponse({'owner': request.user.pk, 'error': PANTRY_LOAD_ERROR}, status=503)
        context['pantry_error'] = PANTRY_LOAD_ERROR
        return render(request, 'pantry/home.html', context, status=503)
    context['items'] = items
    context['soon_count'] = sum(item.use_soon for item in items)
    try:
        context['excluded'] = exclusion_names(request.user)
        state = [request.user.pk, str(timezone.localdate()), context['excluded'], [
            (i.pk, i.ingredient_id, i.display_name, i.storage_location, str(i.expiration_date)) for i in items
        ]]
        version = hashlib.sha256(json.dumps(state).encode()).hexdigest()
        context['pantry_version'] = version
        if request.headers.get('X-Pantry-Version') == version:
            return HttpResponse(status=204)
        if not time_error:
            blocked = blocked_ingredient_ids([ingredient_key(n) for n in context['excluded']])
            matches = recommend(items, blocked, max_minutes, mode)
            if mode != MODE_EXTRA and items:
                context['extra_count'] = len(recommend(items, blocked, max_minutes, MODE_EXTRA)) - len(matches)
            context['matches'] = matches
    except DatabaseError:
        log.warning('recipe availability check failed', exc_info=True)
        if polling:
            return JsonResponse({'owner': request.user.pk, 'error': EXCLUSIONS_ERROR}, status=503)
        context['exclusion_error'] = EXCLUSIONS_ERROR
        return render(request, 'pantry/home.html', context, status=503)
    if polling:
        fragments = {part: render_to_string(f'pantry/_{part}.html', context)
                     for part in ('pantry_stats', 'pantry_items', 'pantry_matches')}
        return JsonResponse({'version': version, 'owner': request.user.pk, 'fragments': fragments})
    return render(request, 'pantry/home.html', context)


@login_required
@require_http_methods(['GET', 'POST'])
def add_item(request):
    if request.method == 'GET':
        # Opening the confirmation step creates the one request ID it will use.
        form = ItemForm(initial={'request_id': uuid.uuid4()})
        return item_form_page(request, form, 'Add an ingredient')
    form = ItemForm(request.POST, user=request.user)
    scanned = request.POST.get('scanned') == '1'
    title = 'Confirm scanned item' if scanned else 'Add an ingredient'
    if not form.is_valid():
        return item_form_page(request, form, title, scanned)
    try:
        item, created = save_confirmed_item(request.user, form)
    except DatabaseError:
        log.warning('pantry save failed', exc_info=True)
        form.add_error(None, SAVE_ERROR)
        return item_form_page(request, form, title, scanned, status=503)
    messages.success(request, f'{item.display_name} saved to your pantry.' if created else
                     f'{item.display_name} was already saved.')
    return redirect(reverse('home') + '#pantry')


@login_required
@require_http_methods(['GET', 'POST'])
def edit_item(request, pk):
    item = get_object_or_404(PantryItem, pk=pk, user=request.user)
    form = ItemForm(request.POST or None, instance=item, user=request.user, with_request_id=False)
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                item = form.save(commit=False)
                item.ingredient = Ingredient.resolve(item.display_name)
                item.save()
        except DatabaseError:
            log.warning('pantry update failed', exc_info=True)
            form.add_error(None, SAVE_ERROR)
        else:
            messages.success(request, 'Ingredient updated.')
            return redirect(reverse('home') + '#pantry')
    return item_form_page(request, form, 'Edit ingredient')


@login_required
@require_http_methods(['GET', 'POST'])
def remove_item(request, pk):
    item = get_object_or_404(PantryItem, pk=pk, user=request.user)
    error = ''
    if request.method == 'POST':
        try:
            item.delete()
        except DatabaseError:
            log.warning('pantry remove failed', exc_info=True)
            error = REMOVE_ERROR
        else:
            messages.success(request, 'Ingredient removed.')
            return redirect(reverse('home') + '#pantry')
    return render(request, 'pantry/remove.html', {'item': item, 'error': error}, status=503 if error else 200)


# --- preferences and consent ---------------------------------------------------

@login_required
@require_http_methods(['GET', 'POST'])
def preferences(request):
    current = list(
        IngredientExclusion.objects.filter(user=request.user).select_related('ingredient')
        .order_by('ingredient__name').values_list('ingredient__name', flat=True)
    )
    form = ExclusionForm(request.POST or None, initial={'exclusions': ', '.join(current)})
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                wanted = {Ingredient.resolve(name).id for name in form.cleaned_data['exclusions']}
                IngredientExclusion.objects.filter(user=request.user).exclude(ingredient_id__in=wanted).delete()
                for ingredient_id in wanted:
                    IngredientExclusion.objects.get_or_create(user=request.user, ingredient_id=ingredient_id)
        except DatabaseError:
            log.warning('exclusions save failed', exc_info=True)
            form.add_error(None, 'Could not save your preferences. Try again.')
        else:
            messages.success(request, 'Preferences saved.')
            return redirect(reverse('home') + '#recipes')
    consents = [
        {'purpose': key, 'label': label, 'active': ConsentRecord.active_for(request.user, key)}
        for key, label in ConsentRecord.PURPOSES
    ]
    return render(request, 'pantry/preferences.html', {
        'form': form, 'catalog': catalog_names(request.user), 'consents': consents, 'ai_enabled': ai.enabled(),
        'provider': ai.provider_label(),
    })


@login_required
@require_http_methods(['GET', 'POST'])
def consent(request, purpose):
    if purpose not in CONSENT_COPY or not ai.enabled():
        raise Http404
    next_url = safe_next(request, reverse('home'))
    if request.method == 'POST' and request.POST.get('provider') == ai.provider():
        ConsentRecord.grant(request.user, purpose)
        messages.success(request, 'Thanks. You can withdraw this permission any time in Preferences.')
        return redirect(next_url)
    return render(request, 'pantry/consent.html', {
        'purpose': purpose, 'copy': CONSENT_COPY[purpose], 'provider': ai.provider_label(), 'provider_id': ai.provider(), 'next': next_url,
        'active': ConsentRecord.active_for(request.user, purpose),
    })


@login_required
@require_POST
def withdraw_consent(request, purpose):
    if purpose not in CONSENT_COPY:
        raise Http404
    ConsentRecord.withdraw(request.user, purpose)
    messages.success(request, 'Permission withdrawn. Nothing more will be sent for this feature.')
    return redirect('preferences')


def consent_redirect(purpose, next_url):
    return redirect(f"{reverse('consent', args=[purpose])}?{urlencode({'next': next_url})}")


# --- AI recipe generation (SD-01) ------------------------------------------------

@login_required
@require_http_methods(['GET', 'POST'])
def generate_recipe(request):
    if not ai.enabled():
        raise Http404
    if request.method == 'GET':
        return redirect(reverse('home') + '#ai')
    if not ConsentRecord.active_for(request.user, ConsentRecord.RECIPE_GENERATION):
        return consent_redirect(ConsentRecord.RECIPE_GENERATION, reverse('home') + '#ai')

    raw_time = request.POST.get('time', '').strip()
    mode = parse_mode(request.POST.get('mode'))
    allow_extra = mode == MODE_EXTRA
    context = {'time': raw_time, 'mode': mode, 'recipe': None, 'error': '', 'fallback': [], 'kind': ''}

    def done(kind, error='', status=200, **extra):
        context.update(kind=kind, error=error, **extra)
        return render(request, 'pantry/ai_recipe.html', context, status=status)

    # 2-3: read ingredients and exclusions (one retry on the read).
    try:
        items = load_pantry(request.user)
    except DatabaseError:
        return done('pantry', PANTRY_LOAD_ERROR, status=503)
    # 4: pantry not empty, valid time limit. Nothing is sent otherwise.
    max_minutes, time_error = parse_time_limit(raw_time)
    if time_error:
        return done('input', time_error)
    if not items:
        return done('input', EMPTY_PANTRY, empty=True)
    if len(items) < ai.MIN_RECIPE_INGREDIENTS:
        return done('input', 'Add at least two pantry items to generate a recipe.', minimum_pantry=True)
    try:
        terms = exclusion_terms(request.user)
        excluded_names = exclusion_names(request.user)
        blocked = blocked_ingredient_ids(terms)
    except DatabaseError:
        log.warning('exclusions read failed', exc_info=True)
        return done('input', EXCLUSIONS_ERROR, status=503)

    usable = [item for item in items if item.ingredient_id not in blocked]
    names = list(dict.fromkeys(item.ingredient.name for item in usable))
    soon = list(dict.fromkeys(item.ingredient.name for item in usable if item.use_soon))
    if len(names) < ai.MIN_RECIPE_INGREDIENTS:
        return done('input', 'Add at least two pantry items to generate a recipe.', minimum_pantry=True)

    # 5-6: one provider call, 30 s timeout, no automatic retry.
    try:
        proposal = ai.request_recipe(names, max_minutes, soon, allow_extra=allow_extra, excluded=excluded_names)
    except ai.AIUnavailable:
        # 6a/8b: offer controlled-source recommendations instead.
        return done('unavailable', ai.RECIPE_UNAVAILABLE, fallback=recommend(items, blocked, max_minutes, mode))
    # 7: validate before display.
    try:
        recipe = ai.validate_recipe(proposal, names, terms, max_minutes, allow_extra=allow_extra, check_elapsed=True)
    except ai.RecipeRejected as exc:
        log.info('AI recipe rejected: %s', exc)
        if max_minutes is not None:
            return done('no_fit', 'We couldn’t find a recipe within your time limit and other filters. '
                        'Adjust the time limit and try again.')
        return done('rejected', ai.RECIPE_REJECTED)
    SavedRecipe.remember(request.user, [recipe])
    return done('ok', recipe=recipe, demo=ai.provider() == 'demo')


# --- recipe chat ---------------------------------------------------------------

CHEF_SESSION_KEY = 'chef'
CHEF_MAX_MESSAGES = 20


def chef_state(request):
    state = request.session.get(CHEF_SESSION_KEY) or {}
    if state.get('provider') != ai.provider():
        state = {'provider': ai.provider()}
    state.setdefault('messages', [])
    state.setdefault('ingredients', [])
    state.setdefault('prefs', {'mode': 'have', 'source': chef.SOURCE_CREATE, 'use_pantry': True, 'time': ''})
    return state


def save_chef_state(request, state):
    state['messages'] = state['messages'][-CHEF_MAX_MESSAGES:]
    state['ingredients'] = state['ingredients'][:40]
    request.session[CHEF_SESSION_KEY] = state


def _setting_label(prefs):
    parts = [dict(MODES)[prefs['mode']], dict(chef.SOURCES)[prefs['source']]]
    if prefs.get('time'):
        parts.append(f"≤ {prefs['time']} min")
    if not prefs.get('use_pantry'):
        parts.append('pantry not included')
    return ' · '.join(parts)


@login_required
@require_http_methods(['GET', 'POST'])
def chef_chat(request):
    if not ai.enabled():
        raise Http404
    if not ConsentRecord.active_for(request.user, ConsentRecord.RECIPE_GENERATION):
        return consent_redirect(ConsentRecord.RECIPE_GENERATION, reverse('chef'))
    state = chef_state(request)
    online = ai.can_search_online()
    if request.method == 'GET':
        prefs = dict(state['prefs'])
        if not online:
            prefs['source'] = chef.SOURCE_CREATE
        form = ChefForm(initial=prefs, online=online)
        return chef_page(request, state, form)

    form = ChefForm(request.POST, online=online)
    if not form.is_valid():
        return chef_page(request, state, form, status=400)
    data = form.cleaned_data
    prefs = {'mode': data['mode'], 'source': data['source'], 'use_pantry': data['use_pantry'],
             'time': str(data['time'] or '')}
    state['prefs'] = prefs
    state['messages'].append({'role': 'user', 'text': data['message'], 'meta': _setting_label(prefs)})

    try:
        items = load_pantry(request.user) if data['use_pantry'] else []
        terms_names = exclusion_names(request.user)
        blocked = blocked_ingredient_ids([ingredient_key(n) for n in terms_names])
    except DatabaseError:
        state['messages'].append({'role': 'assistant', 'text': PANTRY_LOAD_ERROR, 'error': True})
        save_chef_state(request, state)
        return redirect(reverse('chef') + '#latest')
    usable = [item for item in items if item.ingredient_id not in blocked]
    req = chef.ChefRequest(
        message=data['message'], history=state['messages'][:-1], chat_ingredients=state['ingredients'],
        pantry_names=list(dict.fromkeys(i.ingredient.name for i in usable)),
        use_soon=list(dict.fromkeys(i.ingredient.name for i in usable if i.use_soon)),
        excluded_names=terms_names, mode=data['mode'], source=data['source'], max_minutes=data['time'],
    )
    try:
        reply = chef.ask(req)
    except ai.AIUnavailable:
        fallback = recommend(items, blocked, data['time'], data['mode']) if items else []
        state['messages'].append({
            'role': 'assistant', 'text': ai.RECIPE_UNAVAILABLE, 'error': True,
            'fallback': [{'title': m.recipe.title, 'minutes': m.recipe.est_cook_minutes, 'missing': m.missing}
                         for m in fallback[:3]],
        })
    else:
        SavedRecipe.remember(request.user, reply.recipes)
        for name in reply.detected:
            if name not in state['ingredients']:
                state['ingredients'].append(name)
        state['messages'].append({
            'role': 'assistant', 'text': reply.text, 'recipes': reply.recipes, 'sources': reply.sources,
            'demo': ai.provider() == 'demo',
        })
    save_chef_state(request, state)
    return redirect(reverse('chef') + '#latest')


def chef_page(request, state, form, status=200):
    return render(request, 'pantry/chef.html', {
        'form': form, 'messages_list': state['messages'], 'chat_ingredients': state['ingredients'],
        'online': ai.can_search_online(), 'provider': ai.provider(), 'excluded': exclusion_names(request.user),
    }, status=status)


@login_required
@require_POST
def chef_clear(request):
    state = chef_state(request)
    state['messages'], state['ingredients'] = [], []
    save_chef_state(request, state)
    return redirect('chef')


@login_required
@require_POST
def chef_remove_ingredient(request):
    state = chef_state(request)
    name = request.POST.get('name', '')
    state['ingredients'] = [n for n in state['ingredients'] if n != name]
    save_chef_state(request, state)
    return redirect(reverse('chef') + '#ingredients')


# --- AI food-item scan ---------------------------------------------------------

@login_required
@require_http_methods(['GET', 'POST'])
def scan_item(request):
    if not ai.enabled():
        raise Http404
    if not ConsentRecord.active_for(request.user, ConsentRecord.IMAGE_PROCESSING):
        return consent_redirect(ConsentRecord.IMAGE_PROCESSING, reverse('scan_item'))
    form = ScanForm(request.POST or None, request.FILES or None)
    error = ''
    if request.method == 'POST' and form.is_valid():
        upload = form.cleaned_data['photo']
        try:
            data, media_type = ai.check_image(upload)
            suggestion = ai.recognize_food(data, media_type, upload.name)
        except ai.InvalidImage as exc:
            form.add_error('photo', str(exc))
        except ai.NotRecognized:
            error = ai.SCAN_NOT_RECOGNIZED
        except ai.AIUnavailable:
            error = ai.SCAN_UNAVAILABLE
        else:
            # Nothing is saved yet: the user edits and confirms the suggestion.
            confirm = ItemForm(initial={'display_name': suggestion, 'request_id': uuid.uuid4()})
            return item_form_page(request, confirm, 'Confirm scanned item', scanned=True)
    return render(request, 'pantry/scan.html', {
        'form': form, 'error': error, 'demo': ai.provider() == 'demo',
        'max_mb': f"{settings.PANTRYPAL_SCAN_MAX_BYTES / 1_000_000:.1f}",
    })


@never_cache
@login_required
def recipe_box(request):
    return render(request, 'pantry/recipe_box.html', {
        'teammates': (
            get_user_model().objects.filter(is_active=True).exclude(pk=request.user.pk)
            .order_by('username').values_list('username', flat=True)
            if settings.SHARED_DEMO else []
        ),
        'history': SavedRecipe.objects.filter(owner=request.user),
        'inbox': request.user.received_recipes.select_related('sender'),
        'sent': request.user.sent_recipes.select_related('recipient'),
    })


@login_required
@require_POST
def share_recipe(request, pk):
    recipe = get_object_or_404(SavedRecipe, pk=pk, owner=request.user)
    name = request.POST.get('recipient', '').strip()
    recipient = get_user_model().objects.filter(username=name, is_active=True).exclude(pk=request.user.pk).first()
    if recipient is None:
        messages.error(request, 'Enter the exact username of another PantryPal user.')
    else:
        _, created = RecipeDelivery.objects.get_or_create(
            original_recipe_id=recipe.pk, recipient=recipient,
            defaults={'sender': request.user, 'data': recipe.data},
        )
        messages.success(request, f'Recipe sent to {name}.' if created else f'{name} already has this recipe.')
    return redirect('recipe_box')


@login_required
def team_invite(request):
    signer = signing.TimestampSigner(salt='pantry.team-invite')
    token = signer.sign(str(request.user.pk))
    return render(request, 'pantry/team_invite.html', {
        'invite_url': request.build_absolute_uri(reverse('team_signup', args=[token])),
    })
