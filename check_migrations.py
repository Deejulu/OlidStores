from django.db import connection, migrations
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

# Check the node_map for the problematic migration
print("Node map keys for 'core' and 'stores':")
core_nodes = sorted([str(k) for k in loader.graph.node_map.keys() if k[0] in ('core', 'stores', 'delivery')])
for n in core_nodes:
    print(f"  {n}")
