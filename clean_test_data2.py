import os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
import django
django.setup()

from products.models import Category, Product
from orders.models import OrderItem

test_cat_names = [
    'DebugCat', 'Test category', 'Evidence Real', 'Five Run Real',
    'PlaceVerifyCat', 'ProbeCat', 'Probe', 'E2ECat', 'TempCheckCat',
    'Cat A', 'Cat B',
]

for name in test_cat_names:
    cats = list(Category.objects.filter(name=name))
    for cat in cats:
        prods = list(Product.objects.filter(category=cat))
        for p in prods:
            # Nullify OrderItem references
            OrderItem.objects.filter(product=p).update(product=None)
            try:
                p.delete()
                print('Deleted product', p.id, p.name)
            except Exception as e:
                print('ERROR deleting product', p.id, p.name, str(e))
        try:
            cat.delete()
            print('Deleted category', cat.name)
        except Exception as e:
            print('ERROR deleting category', cat.name, str(e))

# Also delete empty Sneakers
for s in list(Category.objects.filter(name='Sneakers')):
    if Product.objects.filter(category=s).count() == 0:
        s.delete()
        print('Deleted empty Sneakers category')

print('Remaining categories:', Category.objects.count())