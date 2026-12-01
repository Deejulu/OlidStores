"""Platform-level public pages, mounted at /stores/.

  /stores/shops/     the shop directory
  /stores/catalog/   the cross-shop product catalog

Both are deliberately cross-store surfaces. The directory lists SHOPS; the
catalog lists PRODUCTS that have opted in from ACTIVE shops. Buying always
happens inside one shop, never from either of these pages.
"""

from django.urls import path

from .catalog_views import catalog
from .directory_views import shop_directory

app_name = 'stores_platform'

urlpatterns = [
    path('shops/', shop_directory, name='directory'),
    path('catalog/', catalog, name='catalog'),
]