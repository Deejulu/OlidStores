import os, sys
os.chdir(r'C:\Users\user\Documents\web proj\E-Stores')
sys.path.insert(0, r'C:\Users\user\Documents\web proj\E-Stores')
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
import django
django.setup()

from django.test import Client
from users.models import CustomUser
from orders.models import Cart, CartItem
from stores.models import Store
from products.models import Product, ProductVariant
import json

cl = Client()
user, _ = CustomUser.objects.get_or_create(username='login_test2', defaults={'email': 'l2@test.com'})
if user.password == '':
    user.set_password('password123')
    user.save()
cl.force_login(user)

store = Store.objects.get(name__iexact='Mama Nkechi Kitchen')
products = list(store.products.all())
product = products[0]
variants = list(product.variants.all())
cart, _ = Cart.objects.get_or_create(user=user)
CartItem.objects.create(cart=cart, product=product, variant=(variants[0] if variants else None), quantity=1, price=product.price)
print(f'Cart has: {product.name} x1')

# Test quote with state + LGA only (no town)
resp = cl.get('/delivery/quote/', {'state': 'Delta', 'lga': 'Warri South', 'town': ''})
data = json.loads(resp.content.decode())
print('Quote (no town):')
print('  available:', data.get('available'))
print('  amount:', data.get('amount'))
print('  message:', data.get('message'))

# Test quote with town
resp2 = cl.get('/delivery/quote/', {'state': 'Delta', 'lga': 'Warri South', 'town': 'Warri'})
data2 = json.loads(resp2.content.decode())
print('Quote (with town Warri):')
print('  available:', data2.get('available'))
print('  amount:', data2.get('amount'))
print('  message:', data2.get('message'))
print('  keys:', list(data2.keys()))

# Simulate exactly what JS does - town not selected means town=''
resp3 = cl.get('/delivery/quote/', {'state': 'Delta', 'lga': 'Warri South'})
data3 = json.loads(resp3.content.decode())
print('Quote (state + LGA only):')
print('  available:', data3.get('available'))
print('  amount:', data3.get('amount'))
print('  message:', data3.get('message'))
