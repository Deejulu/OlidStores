"""Public shop pages, mounted at the site root at /shops/<slug>/.

Separate from the platform-level pages because the two must not share a prefix:
the shop directory lives at /stores/shops/ and the catalog at /stores/catalog/,
so mounting both from a module included at /stores/ would drag every shop page
down to /stores/<slug>/ and break the documented public URL.
"""

from django.urls import path

from . import views

app_name = 'stores'

urlpatterns = [
    path('<slug:shop_slug>/', views.ShopHomeView.as_view(), name='shop_home'),
    path('<slug:shop_slug>/category/<slug:category_slug>/', views.ShopCategoryView.as_view(), name='shop_category'),
    path('<slug:shop_slug>/product/<slug:slug>/', views.ShopProductDetailView.as_view(), name='shop_product_detail'),
    # One shop's own gallery and contact page. The platform /gallery/ and
    # /contact/ pages describe Olid Stores and cannot stand in for these.
    path('<slug:shop_slug>/lookbook/', views.ShopLookbookView.as_view(), name='shop_lookbook'),
    path('<slug:shop_slug>/contact/', views.ShopContactView.as_view(), name='shop_contact'),
    # The About page is a separate screen from Contact: this one carries the
    # shop's story, that one the email, phone and social links the owner typed
    # at signup. They were briefly the same page, which left a nav link
    # labelled "Contact" opening prose.
    path('<slug:shop_slug>/about/', views.ShopAboutView.as_view(), name='shop_about'),
    path('<slug:shop_slug>/kyc/', views.kyc_document_view, name='kyc_document'),
]