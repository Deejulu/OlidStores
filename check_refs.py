import os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
import django
django.setup()

from products.models import Category, Product
from orders.models import OrderItem

# Check what references products
test_cat_names = [
    'DebugCat', 'Test category', 'Evidence Real', 'Five Run Real',
    'PlaceVerifyCat', 'ProbeCat', 'Probe', 'E2ECat', 'TempCheckCat',
    'Cat A', 'Cat B',
]

for name in test_cat_names:
    cats = Category.objects.filter(name=name)
    for cat in cats:
        prods = Product.objects.filter(category=cat)
        for p in prods:
            oi_count = OrderItem.objects.filter(product=p).count()
            print('Product', p.id, p.name, 'OrderItems=', oi_count)