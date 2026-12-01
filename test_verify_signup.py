import os, sys
sys.path.insert(0, os.getcwd())
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
import django; django.setup()

from django.contrib.auth import get_user_model
from stores.models import Store, StoreMembership
from delivery.models import StoreDeliverySettings

User = get_user_model()

# Get the most recent user with first_name 'Signup'
users = User.objects.filter(first_name='Signup').order_by('-id')
if users.exists():
    user = users[0]
    print(f"User: {user.username}, role={user.role}")

    # Check Store
    try:
        store = Store.objects.get(owner=user)
        print(f"\nStore: {store.name}")
        print(f"  bank_code: {store.bank_code}")
        print(f"  account_number: {store.account_number}")
        print(f"  account_holder_name: {store.account_holder_name}")
        print(f"  bank_name: {store.bank_name}")
        print(f"  contact_email: {store.contact_email}")
        print(f"  contact_phone: {store.contact_phone}")
        print(f"  social_links: {getattr(store, 'social_links', 'N/A')}")

        # Check DeliverySettings
        try:
            delivery = StoreDeliverySettings.objects.get(store=store)
            print(f"\nDelivery Settings:")
            print(f"  base_state: {delivery.base_state}")
            print(f"  base_lga: {delivery.base_lga}")
            print(f"  base_price: {delivery.base_price}")
        except Exception as e:
            print(f"\nDelivery Settings error: {e}")

        # Check StoreMembership
        memberships = StoreMembership.objects.filter(user=user)
        print(f"\nMemberships: {[(m.role, m.store.name) for m in memberships]}")

        all_ok = (
            store.bank_code == '011' and
            store.account_number == '0123456789' and
            store.account_holder_name == 'Signup Test User' and
            store.bank_name == 'First Bank' and
            store.contact_email == 'shop@test.com' and
            delivery.base_state == 'Lagos' and
            delivery.base_lga == 'Lagos Island' and
            str(delivery.base_price) == '500.00'
        )
        print(f"\nAll bank details verified: {all_ok}")
    except Store.DoesNotExist:
        print("Store not created!")
else:
    print("No test user found")
