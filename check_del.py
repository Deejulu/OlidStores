import os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
import django
django.setup()

from products.models import Product
from django.db.models.deletion import Collector
from django.db import connection

p = Product.objects.get(id=241)
collector = Collector(using='default')
collector.collect([p])
print('Objects to delete:')
for model, instances in collector.data.items():
    print(f'  {model}: {len(instances)}')
print('Protected (cannot delete):')
for model, instances in collector.protected.items() if hasattr(collector, 'protected') else []:
    print(f'  {model}: {len(instances)}')
"