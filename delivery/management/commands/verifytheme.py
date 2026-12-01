from django.core.management.base import BaseCommand
from django.test import Client
from django.urls import reverse
from users.models import CustomUser
from stores.models import Store, StoreMembership


class Command(BaseCommand):
    def handle(self, *a, **o):
        shop = Store.objects.get(slug='olid-stores')
        shop.theme_color = '#c2410c'
        shop.save()
        u = CustomUser.objects.filter(store_memberships__store=shop).first()
        StoreMembership.objects.get_or_create(store=shop, user=u, defaults={'role': 'owner'})
        c = Client()
        c.force_login(u)
        h = c.get(reverse('stores:shop_home', args=[shop.slug])).content.decode()

        self.stdout.write('--- the theme block the vendor colour produces ---')
        i = h.find('.main-content {')
        if i < 0:
            self.stdout.write('NOT RENDERED')
        else:
            self.stdout.write(h[i - 240:i + 300])

        self.stdout.write('')
        self.stdout.write('--- checks ---')
        self.stdout.write('  --primary aliased: '
                          + ('YES' if '--primary: #c2410c' in h else 'NO'))
        self.stdout.write('  dark shade computed: '
                          + ('YES' if 'color-mix(in srgb, #c2410c 78%' in h else 'NO'))
        self.stdout.write('  scoped, not :root: '
                          + ('YES' if ':root { --shop-accent' not in h
                              and '--shop-accent: #c2410c' in h else 'NO'))
        self.stdout.write(f'  existing var(--primary) usages themed: {h.count("var(--primary")}')

        shop.theme_color = ''
        shop.save()
        h2 = c.get(reverse('stores:shop_home', args=[shop.slug])).content.decode()
        self.stdout.write('')
        self.stdout.write('  no vendor colour -> no override: '
                          + ('YES' if '.main-content {\n    --shop-accent' not in h2 else 'NO'))
