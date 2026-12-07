from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods
from .forms import ItemForm, PreferenceForm, SignUpForm
from .models import PantryItem, Preference
from .recipes import matches

@require_http_methods(['GET','POST'])
def signup(request):
    if request.user.is_authenticated:
        return redirect('home')
    form = SignUpForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                user = form.save()
                Preference.objects.create(user=user)
        except IntegrityError:
            form.add_error(None, 'Could not create this account. Please try again.')
        else:
            login(request,user)
            return redirect('home')
    return render(request,'pantry/signup.html',{'form':form})

@login_required
def home(request):
    items = list(PantryItem.objects.filter(user=request.user))
    preference, _ = Preference.objects.get_or_create(user=request.user)
    raw_time = request.GET.get('time','').strip()
    time_error = ''
    max_time = None
    if raw_time:
        if not raw_time.isascii() or not raw_time.isdigit() or int(raw_time) < 1:
            time_error = 'Enter a whole number greater than 0, or clear the time filter.'
        else:
            max_time = int(raw_time)
    recipes = [] if time_error else matches(items,preference.exclusions,max_time)
    return render(request,'pantry/home.html',{'items':items,'recipes':recipes,'time':raw_time,'time_error':time_error,'preference':preference,'soon_count':sum(i.date_label.startswith('Use soon') for i in items)})

@login_required
@require_http_methods(['GET','POST'])
def add_item(request):
    form = ItemForm(user=request.user, data=request.POST or None)
    if request.method == 'POST' and form.is_valid():
        item = form.save(commit=False)
        item.user = request.user
        item.save()
        messages.success(request,'Ingredient added.')
        return redirect('home')
    return render(request,'pantry/item_form.html',{'form':form,'title':'Add an ingredient'})

@login_required
@require_http_methods(['GET','POST'])
def edit_item(request,pk):
    item = get_object_or_404(PantryItem,pk=pk,user=request.user)
    form = ItemForm(user=request.user, data=request.POST or None,instance=item)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request,'Ingredient updated.')
        return redirect('home')
    return render(request,'pantry/item_form.html',{'form':form,'title':'Edit ingredient'})

@login_required
@require_http_methods(['GET','POST'])
def remove_item(request,pk):
    item = get_object_or_404(PantryItem,pk=pk,user=request.user)
    if request.method == 'POST':
        item.delete()
        messages.success(request,'Ingredient removed.')
        return redirect('home')
    return render(request,'pantry/remove.html',{'item':item})

@login_required
@require_http_methods(['GET','POST'])
def preferences(request):
    preference, _ = Preference.objects.get_or_create(user=request.user)
    form = PreferenceForm(request.POST or None,instance=preference)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request,'Preferences saved.')
        return redirect('home')
    return render(request,'pantry/preferences.html',{'form':form})

@login_required
@require_http_methods(['GET','POST'])
def delete_account(request):
    error = ''
    if request.method == 'POST':
        if not request.user.check_password(request.POST.get('password','')):
            error = 'Password was not correct. Your account was not deleted.'
        else:
            request.user.delete()
            messages.success(request,'Your account and its pantry data have been deleted.')
            return redirect('login')
    return render(request,'pantry/delete_account.html',{'error':error})
