from django.urls import path

from . import cms_views, views

app_name = 'delivery'

urlpatterns = [
    path('pricing/', views.delivery_pricing, name='delivery_pricing'),
    path('zones/', views.delivery_zones, name='delivery_zones'),
    path('locations/', views.delivery_locations, name='delivery_locations'),
    # Public, customer-facing JSON. The admin screens for these same objects
    # live under /admin-dashboard/delivery/ and must stay out of this prefix.
    path('cities/api/', views.cities_api, name='cities_api'),
    path('towns/api/', views.towns_api, name='towns_api'),
    path('towns/by-lga/', views.towns_by_lga_api, name='towns_by_lga_api'),
    path('quote/', views.delivery_quote_api, name='delivery_quote_api'),
    path('lgas/', views.lgas_api, name='lgas_api'),
    path('lgas/api/', views.lgas_api, name='lgas_api_all'),
    path('states/', views.states_api, name='states_api'),
    path('size-rules/', views.size_rules_json, name='size_rules_json'),
]

# Screens that live inside Content Management but are served by this app.
urlpatterns += [
    path('cms/settings/', cms_views.cms_delivery_settings, name='cms_delivery_settings'),
]
