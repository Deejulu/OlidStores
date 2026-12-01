import os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
import django
django.setup()

from products.models import Product
from django.db import connection

for pid in [241, 722]:
    p = Product.objects.filter(id=pid).first()
    if p:
        print('Product', pid, p.name)
        # Check all tables for references to this product
        with connection.cursor() as cursor:
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = [r[0] for r in cursor.fetchall()]
            for table in tables:
                try:
                    cursor.execute(f"PRAGMA table_info({table})")
                    cols = [r[1] for r in cursor.fetchall()]
                    for col in cols:
                        if 'product' in col.lower() and col.lower() != 'product_id' or col.lower() == 'product_id':
                            cursor.execute(f"SELECT COUNT(*) FROM {table} WHERE {col} = ?", [pid])
                            count = cursor.fetchone()[0]
                            if count > 0:
                                print(f'  {table}.{col} = {count}')
                except Exception as e:
                    pass
    else:
        print('Product', pid, 'not found')