import os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
import django
django.setup()

from products.models import Category, Product
from django.db import transaction

# Test/debug categories to remove
test_cat_names = [
    'DebugCat', 'Test category', 'Evidence Real', 'Five Run Real',
    'PlaceVerifyCat', 'ProbeCat', 'Probe', 'E2ECat', 'TempCheckCat',
    'Cat A', 'Cat B',
]

with transaction.atomic():
    for name in test_cat_names:
        cats = Category.objects.filter(name=name)
        for cat in cats:
            # Delete products in this category
            prods = Product.objects.filter(category=cat)
            print(f'Deleting {prods.count()} products in category "{cat.name}" (id={cat.id})')
            prods.delete()
            cat.delete()
            print(f'  Deleted category "{name}"')

# Also delete Sneakers if it has 0 products
sneakers = Category.objects.filter(name='Sneakers')
for s in sneakers:
    if Product.objects.filter(category=s).count() == 0:
        print(f'Deleting empty Sneakers category (id={s.id})')
        s.delete()

print('Done. Remaining categories:', Category.objects.count())