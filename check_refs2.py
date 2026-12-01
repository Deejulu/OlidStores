import os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
import django
django.setup()
from django.apps import apps
for app in apps.get_app_configs():
    for model in app.get_models():
        for field in model._meta.get_fields():
            if hasattr(field, 'related_model') and field.related_model and 'Product' in str(field.related_model):
                od = getattr(field, 'on_delete', 'N/A')
                print(app.label, model.__name__, field.name, field.related_model, 'on_delete=', od)