import os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
import django
django.setup()

from django.db import connection
from django.db.migrations.loader import MigrationLoader

loader = MigrationLoader(connection)
print("Apps in disk_migrations:", sorted(set(k[0] for k in loader.disk_migrations.keys())))
print()

# Check what's in the database migration records
with connection.cursor() as cursor:
    cursor.execute("SELECT app, name FROM django_migrations WHERE app IN ('stores', 'core', 'delivery') ORDER BY app, id")
    rows = cursor.fetchall()
    print("DB migration records (stores/core/delivery):")
    for r in rows:
        print(f"  {r[0]}: {r[1]}")
print()

# Check the node_map
node_keys = sorted([str(k) for k in loader.graph.node_map.keys() if k[0] in ('core', 'stores', 'delivery')])
print("Node map keys for core/stores/delivery:")
for n in node_keys:
    print(f"  {n}")
