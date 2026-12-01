import os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
import django
django.setup()

from products.models import Category
cats = Category.objects.all()
print('Total categories:', cats.count())
for c in cats:
    print(c.id, c.name)