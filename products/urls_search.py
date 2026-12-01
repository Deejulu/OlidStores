from django.urls import path
from .views import search

# Own app namespace, so including this module at /search/ does not collide
# with the 'products' app namespace used by /shop/.
app_name = 'products_search'

urlpatterns = [
    path('', search, name='search'),
]
