import os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
import django
django.setup()

from admin_dashboard.seed_vendors import purge_sample_stores
from stores.models import Store
from orders.models import Order, OrderNumberSequence
from users.models import CustomUser
from orders.models import OrderItem, PaymentTransaction
from products.models import Product
from delivery.models import StoreDeliverySettings, StoreDeliveryBand
from stores.models import StoreAdjustment, VendorConversation, VendorMessage
from admin_dashboard.seed_vendors import _raw_delete_where
from users.models_activity import Activity
import re

print('Before cleanup - total stores:', Store.objects.count())

# 1. Purge all sample stores (sample- prefix) with attached rows
# First delete StoreLocationBand (PROTECT on StoreDeliveryBand prevents cascade)
from delivery.models import StoreLocationBand as SLB
sample_ids = list(Store.objects.filter(slug__startswith='sample-').values_list('id', flat=True))
if sample_ids:
    SLB.objects.filter(store_id__in=sample_ids).delete()
result = purge_sample_stores(delete_attached_rows=True)
print('Purge result:', result)

# 2. Delete non-sample test stores (keep German clothing and Olid Stores)
test_slugs = ['test-shop', 'dashboard-shop-4', 'dashboard-shop-3', 'dashboard-test-shop-2',
              'vendor-shop', 'ngozi-fashion', 'store-b', 'store-a', 'broeaf', 'german-clothing']
test_store_ids = list(Store.objects.filter(slug__in=test_slugs).values_list('id', flat=True))

if test_store_ids:
    Activity.objects.filter(store_id__in=test_store_ids).delete()
    _raw_delete_where(
        StoreAdjustment,
        'store_id IN ({})'.format(', '.join(['%s'] * len(test_store_ids))),
        test_store_ids,
    )
    thread_ids = list(VendorConversation.objects.filter(store_id__in=test_store_ids).values_list('pk', flat=True))
    if thread_ids:
        _raw_delete_where(VendorMessage, 'conversation_id IN ({})'.format(', '.join(['%s'] * len(thread_ids))), thread_ids)
        VendorConversation.objects.filter(pk__in=thread_ids).delete()
    OrderItem.objects.filter(order__store_id__in=test_store_ids).delete()
    PaymentTransaction.objects.filter(store_id__in=test_store_ids).delete()
    Order.objects.filter(store_id__in=test_store_ids).delete()
    from delivery.models import StoreLocationBand
    StoreLocationBand.objects.filter(store_id__in=test_store_ids).delete()
    StoreDeliveryBand.objects.filter(store_id__in=test_store_ids).delete()
    StoreDeliverySettings.objects.filter(store_id__in=test_store_ids).delete()
    Product.objects.filter(store_id__in=test_store_ids).delete()
    Store.objects.filter(id__in=test_store_ids).delete()
print('Test stores deleted:', len(test_store_ids))

# 3. Delete sample users
print('Deleted sample users:', CustomUser.objects.filter(username__startswith='sample.').count())
CustomUser.objects.filter(username__startswith='sample.').delete()

# 4. Reset order number sequence
max_num = 0
for num in Order.objects.values_list('number', flat=True):
    m = re.search(r'EST-2026-(\d+)', str(num))
    if m:
        max_num = max(max_num, int(m.group(1)))
print('Max order number:', max_num)
seq, _ = OrderNumberSequence.objects.get_or_create(year=2026, defaults={'last_value': max_num})
seq.last_value = max_num + 10
seq.save(update_fields=['last_value'])
print('Sequence set to:', seq.last_value)

print()
print('Remaining stores:')
for s in Store.objects.all().values_list('slug', 'name', 'status'):
    print(f'  {s}')
print('Cleanup done.')
