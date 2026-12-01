import os, sys
sys.path.insert(0, os.getcwd())
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
import django; django.setup()

# Patch with correct format
import paystack.client as pm
class FPC:
    def __init__(self, **kw): pass
    def list_banks(self): return [{'name': 'First Bank of Nigeria', 'code': '011', 'country': 'NG', 'currency': 'NGN'}]
pm.PaystackClient = FPC

from users.views_verification import _resolve_bank_name
result = _resolve_bank_name('011')
print(f"resolve_bank_name('011') = {repr(result)}")
result2 = _resolve_bank_name('000001')
print(f"resolve_bank_name('000001') (not in list) = {repr(result2)}")
