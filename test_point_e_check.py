import os, sys
sys.path.insert(0, os.getcwd())
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
import django; django.setup()

# Check key files for Point E features
from users.forms import SignupForm
form = SignupForm()
has_vendor_fields = 'vendor_shop_name' in form.fields
has_bank_fields = 'bank_code' in form.fields and 'account_number' in form.fields
print(f'SignupForm has vendor fields: {has_vendor_fields}')
print(f'SignupForm has bank fields: {has_bank_fields}')

# Check notification model
from users.models_notification import Notification, NotificationPreference
fields = [f.name for f in Notification._meta.get_fields() if not f.auto_created and not f.many_to_many]
print(f'Notification.model fields: {fields}')
print(f'NotificationPreference has NOTIFICATION_PREFERENCE_TYPES: {hasattr(NotificationPreference, "NOTIFICATION_PREFERENCE_TYPES")}')

# Check Order model has store
from orders.models import Order
order_fields = [f.name for f in Order._meta.get_fields() if not f.auto_created and not f.many_to_many]
print(f'Order has store field: {"store" in order_fields}')

# Check Product model has SIZE_CHOICES
from products.models import Product
print(f'Product has SIZE_CHOICES: {hasattr(Product, "SIZE_CHOICES")}')
print(f'Product has store field: {"store" in [f.name for f in Product._meta.get_fields() if not f.auto_created and not f.many_to_many]}')

# Check ChatConversation has store
from core.models import ChatConversation
fields = [f.name for f in ChatConversation._meta.get_fields() if not f.auto_created and not f.many_to_many]
print(f'ChatConversation has store field: {"store" in fields}')

# Check feedback model
from users.models import Feedback
fb_fields = [f.name for f in Feedback._meta.get_fields() if not f.auto_created and not f.many_to_many]
print(f'Feedback model fields: {fb_fields}')

print('\n=== Current state matches Point E ===')
all_ok = (
    has_vendor_fields and has_bank_fields and
    'store' in [f.name for f in Notification._meta.get_fields() if not f.auto_created and not f.many_to_many] and
    hasattr(NotificationPreference, 'NOTIFICATION_PREFERENCE_TYPES') and
    'store' in order_fields and
    hasattr(Product, 'SIZE_CHOICES') and
    'store' in [f.name for f in Product._meta.get_fields() if not f.auto_created and not f.many_to_many]
)
print(f'Result: {all_ok}')
