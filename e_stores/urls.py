import os
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.shortcuts import redirect
from django.http import HttpResponse
from django.views.generic import TemplateView

# Import the checkout view directly so /checkout/ serves the checkout page
from orders.views import checkout_view
from products.views import quick_view_product

urlpatterns = [
	path('admin/', admin.site.urls),
	path('', include(('core.urls', 'core'), namespace='core')),
	# Each vendor's own shop, at /shops/<slug>/. Scoped by the shop slug in the URL.
	path('shops/', include(('stores.urls_public', 'stores'), namespace='stores')),
	# Platform-level public pages: the shop directory and the cross-shop catalog.
	# Both are deliberately cross-store surfaces.
	path('stores/', include(('stores.urls_platform', 'stores_platform'), namespace='stores_platform')),
	# Super Admin oversight. Cross-store by design and audit-logged.
	path('platform/', include(('stores.urls_admin', 'stores_admin'), namespace='stores_admin')),
	# Vendor dashboard. Scoped by membership, never by a URL parameter.
	path('vendor/', include(('stores.urls_vendor', 'stores_vendor'), namespace='stores_vendor')),
	path('shop/', include(('products.urls', 'products'), namespace='products')),
	# Backwards-compatible quick-view endpoint used by older shop-page JavaScript.
	path('products/<int:pk>/quick-view/', quick_view_product, name='product_quick_view_compat'),
	path('cart/', include(('orders.urls', 'orders'), namespace='orders')),
	# Search is a top-level URL used by the header search form.
	# NOTE: this include must NOT claim the 'products' app namespace. It used to
	# (via the ('products.urls_search', 'products') tuple) which made two root
	# includes share one app namespace, and reverse('products:shop') then failed
	# with NoReverseMatch on the /search/ page.
	path('search/', include('products.urls_search', namespace='products_search')),
	# Provide a direct checkout route (kept for backward compatibility) and also keep the cart checkout under /cart/checkout/
	path('checkout/', checkout_view, name='checkout'),
	path('accounts/', include('users.urls')),
	path('admin-dashboard/', include('admin_dashboard.urls', namespace='admin_dashboard')),
path('delivery/', include('delivery.urls', namespace='delivery')),
	path('tools/pdf-to-word/', include(('doc_converter.urls', 'doc_converter'), namespace='doc_converter')),
	# SEO files
	path('sitemap.xml', TemplateView.as_view(template_name='sitemap.xml', content_type='application/xml')),
	path('robots.txt', TemplateView.as_view(template_name='robots.txt', content_type='text/plain')),
]

if settings.DEBUG or os.getenv('SERVE_MEDIA', 'False').lower() in ('1', 'true', 'yes'):
	urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
