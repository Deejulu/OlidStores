import os, sys, re
sys.path.insert(0, os.getcwd())
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
import django; django.setup()

from django.test import Client
client = Client()
r = client.get('/')
html = r.content.decode()

css_links = re.findall(r'href="([^"]*\.css[^"]*)"', html)
print('CSS files loaded:')
for l in css_links:
    print(f'  {l}')

inline_styles = html.count('<style>')
print(f'\nInline <style> blocks: {inline_styles}')
print(f'app.css linked: {"app.css" in html}')
print(f'base-layout.css linked: {"base-layout.css" in html}')

# Check for critical CSS classes that should exist
critical = ['hero', 'featured', 'product-grid', 'main-header', 'floating-cart']
for cls in critical:
    print(f'Has .{cls}: {cls in html}')
