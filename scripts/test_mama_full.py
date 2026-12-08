import os, sys
os.chdir(r'C:\Users\user\Documents\web proj\E-Stores')
sys.path.insert(0, r'C:\Users\user\Documents\web proj\E-Stores')
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
import django
django.setup()

from django.test import Client
from orders.models import Cart, CartItem
from stores.models import Store
from users.models import CustomUser
import json

# Create/authenticate user
cl = Client()
user, _ = CustomUser.objects.get_or_create(username='test_customer', defaults={'email': 'c@test.com'})
if user.password == '':
    user.set_password('password123')
    user.save()
cl.force_login(user)

# Get Mama Nkechi Kitchen store
store = Store.objects.get(name__iexact='Mama Nkechi Kitchen')
products = list(store.products.all())
product = products[0]
variants = list(product.variants.all())

# Create cart with item
cart, _ = Cart.objects.get_or_create(user=user)
CartItem.objects.create(cart=cart, product=product, variant=(variants[0] if variants else None), quantity=1, price=product.price)
print(f'Cart created with: {product.name}')

# Now test quote API with authenticated client (has session cookie)
for town in ['Warri', 'Ugborikoko', '']:
    resp = cl.get('/delivery/quote/', {'state': 'Delta', 'lga': 'Warri South', 'town': town})
    data = json.loads(resp.content.decode())
    avail = data.get('available')
    amt = data.get('amount')
    msg = data.get('message')
    zone = data.get('zone')
    print(f'Quote town={town!r}: available={avail}, amount={amt}, zone={zone}, message={msg}')
