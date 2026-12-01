import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
django.setup()

from core.models import SiteContent

n = SiteContent.objects.filter(background_style='video').update(background_style='gradient_blue')
print('Fixed', n, "rows with background_style='video' -> 'gradient_blue'")

# Verify the choices no longer include 'video'
from core.models import SiteContent as SC
choices = dict(SC.BACKGROUND_STYLE_CHOICES)
print('video in choices:', 'video' in choices)
print('num choices:', len(choices))
