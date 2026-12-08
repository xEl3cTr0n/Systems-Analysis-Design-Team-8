from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('signup/', views.signup, name='signup'),
    path('join/<str:invitation>/', views.signup, name='team_signup'),
    path('team/invite/', views.team_invite, name='team_invite'),
    path('recipe-box/', views.recipe_box, name='recipe_box'),
    path('recipe-box/<int:pk>/share/', views.share_recipe, name='share_recipe'),
    path('login/', auth_views.LoginView.as_view(template_name='pantry/login.html'), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('items/add/', views.add_item, name='add_item'),
    path('items/scan/', views.scan_item, name='scan_item'),
    path('items/<int:pk>/edit/', views.edit_item, name='edit_item'),
    path('items/<int:pk>/remove/', views.remove_item, name='remove_item'),
    path('recipes/generate/', views.generate_recipe, name='generate_recipe'),
    path('chef/', views.chef_chat, name='chef'),
    path('chef/clear/', views.chef_clear, name='chef_clear'),
    path('chef/ingredients/remove/', views.chef_remove_ingredient, name='chef_remove_ingredient'),
    path('preferences/', views.preferences, name='preferences'),
    path('consent/<str:purpose>/', views.consent, name='consent'),
    path('consent/<str:purpose>/withdraw/', views.withdraw_consent, name='withdraw_consent'),
    path('account/delete/', views.delete_account, name='delete_account'),
]
