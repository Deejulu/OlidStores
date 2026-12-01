import os, django, asyncio

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
django.setup()

from django.test import Client
from stores.models import Store, StoreMembership
from django.contrib.auth import get_user_model
from playwright.async_api import async_playwright

User = get_user_model()
store = Store.objects.get(slug='german-clothing')
m = StoreMembership.objects.filter(store=store, user__is_superuser=False).first()
c = Client()
user = m.user if m else User.objects.filter(is_superuser=True).first()
c.force_login(user)
COOKIE = c.cookies['sessionid'].value

OUT = r'C:\Users\user\AppData\Local\Temp\kilo'

async def main():
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        ctx = await b.new_context(viewport={'width': 1440, 'height': 1100})
        await ctx.add_cookies([{'name': 'sessionid', 'value': COOKIE,
                                'domain': '127.0.0.1', 'path': '/'}])
        page = await ctx.new_page()

        console = []
        page.on('console', lambda msg: console.append(f"{msg.type}: {msg.text}"))

        try:
            await page.goto('http://127.0.0.1:8000/vendor/preview/', wait_until='domcontentloaded', timeout=30000)
            await page.wait_for_timeout(3000)
        except Exception as e:
            print('Navigation failed:', e)
            await b.close()
            return

        header = await page.query_selector('header.main-header')
        print('header element found:', header is not None)
        if header:
            box = await header.bounding_box()
            print('header bounding box:', box)
            print('header visible:', bool(box and box['width'] > 0 and box['height'] > 0))
            html = await header.inner_html()
            print('header HTML length:', len(html))
            print('header contains nav:', 'nav-link' in html)

        nav_links = await page.query_selector_all('header.main-header .nav-link')
        print('nav links in header:', len(nav_links))
        for i, link in enumerate(nav_links[:10]):
            text = (await link.inner_text()).strip()
            print(f'  link {i}: {text[:50]}')

        print('\nConsole messages:')
        for msg in console[-20:]:
            print(' ', msg)

        await page.screenshot(path=f'{OUT}/header_state.png', full_page=False)
        print('\nScreenshot saved to header_state.png')
        await b.close()

asyncio.run(main())
