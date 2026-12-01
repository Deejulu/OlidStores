import os, django, asyncio, re

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
django.setup()

from django.contrib.auth import get_user_model
from django.test import Client
from stores.models import Store, StoreMembership

User = get_user_model()
store = Store.objects.get(slug='german-clothing')
m = StoreMembership.objects.filter(store=store, user__is_superuser=False).first()
c = Client()
c.force_login(m.user if m else User.objects.filter(is_superuser=True).first())
COOKIE = c.cookies['sessionid'].value

OUT = r'C:\Users\user\AppData\Local\Temp\kilo'


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        ctx = await b.new_context(viewport={'width': 1440, 'height': 1100})
        await ctx.add_cookies([{'name': 'sessionid', 'value': COOKIE,
                                'domain': '127.0.0.1', 'path': '/'}])
        page = await ctx.new_page()

        await page.goto('http://127.0.0.1:8000/vendor/preview/', wait_until='networkidle', timeout=45000)
        await page.wait_for_timeout(1200)

        scope = await page.evaluate("() => typeof shopScope !== 'undefined' ? shopScope : '(undefined)'")
        print('shopScope sent by the page :', scope)

        console = []
        page.on('console', lambda msg: console.append(msg.text))

        # Click the first eye / quick-view button on a card.
        btn = await page.query_selector('.quick-view-btn, [onclick*="quickView"], .action-btn.bi-eye')
        if btn is None:
            btns = await page.query_selector_all('.product-card button, .product-card .action-btn')
            print('card buttons found         :', len(btns))
            for i, bb in enumerate(btns[:8]):
                print('   ', i, (await bb.get_attribute('class')) or '', (await bb.inner_text()).strip()[:24])
        else:
            await btn.click()
            await page.wait_for_timeout(2500)
            body = await page.inner_text('body')
            print('page still shows the error?:',
                  'no longer available' in body or 'Could not add to cart' in body)
            print('product visible in modal?  :', 'Jersey Lounge Trousers' in body
                  or 'Waxed Cotton' in body or 'Wool Overcoat' in body)
            await page.screenshot(path=f'{OUT}/eyefix.png')
        await b.close()

asyncio.run(main())