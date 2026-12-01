import os, re, json
os.environ['DJANGO_SETTINGS_MODULE'] = 'e_stores.settings'
import django
django.setup()

from django.test import Client
from users.models import CustomUser
from stores.models import Store, StoreMembership
from products.models import Product, Category
from orders.models import Order, Cart
from django.core.management import call_command
from io import StringIO

results = {'admin': [], 'vendor': [], 'customer': [], 'issues': []}

def check_url(client, url, name, role):
    try:
        resp = client.get(url)
        status = resp.status_code
        content = resp.content.decode('utf-8', errors='replace')
        content_len = len(content)
        result = {'url': url, 'name': name, 'status': status, 'content_length': content_len}
        results[role].append(result)
        if status == 404:
            results['issues'].append(f'[404] {role}: {url} ({name})')
        elif status == 500:
            # Extract error type
            err_match = re.search(r'(OperationalError|TemplateSyntaxError|AttributeError|TypeError|ValueError|KeyError)\s*[\(:](.+?)\)', content[:5000])
            err = err_match.group(0)[:200] if err_match else 'Unknown error'
            results['issues'].append(f'[500] {role}: {url} ({name}) - {err}')
    except Exception as e:
        results['issues'].append(f'[EXC] {role}: {url} ({name}) - {str(e)[:200]}')

# === ADMIN PERSPECTIVE ===
print("=" * 60)
print("ADMIN PERSPECTIVE")
print("=" * 60)

admin = CustomUser.objects.filter(is_superuser=True).first()
admin_client = Client()
admin_client.force_login(admin)

admin_pages = [
    ('/admin-dashboard/', 'Dashboard Home'),
    ('/admin-dashboard/orders/', 'Orders List'),
    ('/admin-dashboard/orders/pending/', 'Pending Orders'),
    ('/admin-dashboard/products/', 'Products List'),
    ('/admin-dashboard/products/add/', 'Add Product'),
    ('/admin-dashboard/categories/', 'Categories List'),
    ('/admin-dashboard/categories/add/', 'Add Category'),
    ('/admin-dashboard/customers/', 'Customers List'),
    ('/admin-dashboard/analytics/', 'Analytics Dashboard'),
    ('/admin-dashboard/content/', 'Content Management'),
    ('/admin-dashboard/feedback/', 'Feedback'),
    ('/admin-dashboard/chat/', 'Live Chat'),
    ('/admin-dashboard/payments/', 'Payments Dashboard'),
    ('/admin-dashboard/profile/', 'Admin Profile'),
    # These URLs are referenced in templates but may not exist
    ('/admin-dashboard/management/', 'Management Center'),
    ('/admin-dashboard/inventory/', 'Inventory Management'),
    ('/admin-dashboard/my-shop/', 'Personal Shop'),
    ('/admin-dashboard/analytics/vendors/general/', 'Vendor Analytics'),
]

for url, name in admin_pages:
    check_url(admin_client, url, name, 'admin')
    print(f"  {name:30s} {url:50s} -> {results['admin'][-1]['status']}")

# === VENDOR PERSPECTIVE ===
print("\n" + "=" * 60)
print("VENDOR PERSPECTIVE")
print("=" * 60)

# Find a vendor with an active store
vendor_user = None
for u in CustomUser.objects.filter(role='customer'):
    if Store.objects.filter(owner=u, status='active').exists():
        vendor_user = u
        break

if vendor_user:
    vendor_client = Client()
    vendor_client.force_login(vendor_user)
    
    store = Store.objects.filter(owner=vendor_user, status='active').first()
    print(f"  Vendor: {vendor_user.username}, Store: {store.name} ({store.slug})")
    
    vendor_pages = [
        ('/vendor/', 'Vendor Dashboard'),
        (f'/vendor/orders/', 'Vendor Orders'),
        (f'/vendor/products/', 'Vendor Products'),
        (f'/vendor/analytics/', 'Vendor Analytics'),
        (f'/vendor/settings/', 'Vendor Settings'),
        (f'/shops/{store.slug}/', f'Storefront ({store.slug})'),
        (f'/shops/{store.slug}/lookbook/', 'Vendor Lookbook'),
        (f'/stores/{store.slug}/', f'Store Catalog'),
        (f'/vendor/preview/lookbook/', 'Lookbook Preview'),
    ]
    
    for url, name in vendor_pages:
        check_url(vendor_client, url, name, 'vendor')
        print(f"  {name:30s} {url:50s} -> {results['vendor'][-1]['status']}")
else:
    print("  No active vendor found")

# === CUSTOMER PERSPECTIVE ===
print("\n" + "=" * 60)
print("CUSTOMER PERSPECTIVE")
print("=" * 60)

customer = CustomUser.objects.filter(role='customer').first()
customer_client = Client()

customer_pages = [
    ('/', 'Home Page'),
    ('/shop/', 'Shop'),
    ('/search/?q=test', 'Search'),
    ('/gallery/', 'Gallery/Lookbook'),
    ('/contact/', 'Contact'),
    ('/about/', 'About'),
    ('/faq/', 'FAQ'),
    ('/cart/', 'Cart'),
    ('/checkout/', 'Checkout'),
    ('/accounts/login/', 'Login'),
    ('/accounts/signup/', 'Signup'),
]

for url, name in customer_pages:
    check_url(customer_client, url, name, 'customer')
    print(f"  {name:30s} {url:50s} -> {results['customer'][-1]['status']}")

# Check if logged in customer pages work
if customer:
    customer_client.force_login(customer)
    logged_in_pages = [
        ('/accounts/profile/', 'Profile'),
        ('/cart/order-history/', 'Order History'),
        ('/accounts/wishlist/', 'Wishlist'),
    ]
    for url, name in logged_in_pages:
        check_url(customer_client, url, name, 'customer')
        print(f"  {name:30s} {url:50s} -> {results['customer'][-1]['status']}")

# === Issues Summary ===
print("\n" + "=" * 60)
print("ISSUES FOUND")
print("=" * 60)
for issue in results['issues']:
    print(f"  {issue}")

print(f"\nTotal issues: {len(results['issues'])}")
print(f"Admin pages tested: {len(results['admin'])}")
print(f"Vendor pages tested: {len(results['vendor'])}")
print(f"Customer pages tested: {len(results['customer'])}")
