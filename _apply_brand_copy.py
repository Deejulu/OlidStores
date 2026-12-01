"""Realign the About and Homepage copy to the marketplace brand.

Runs against the development database only. It updates the rows Content
Management already reads, so David edits the new copy from the CMS afterwards.
"""
import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'e_stores.settings')
django.setup()

from core.models import SiteContent

ABOUT_TITLE = 'About Olid Stores'

ABOUT_BODY = """Olid Stores is an online marketplace where independent vendors each run their own shop.

Every seller on Olid Stores has a shop of their own, at their own address, with their own products, their own prices and their own customers. We build the storefront, the checkout, the delivery pricing and the payments, and we take care of running the platform. What we do not do is decide what a shop sells, who it sells to, or how it presents itself.

That means when you buy from Olid Stores, you are buying from a particular vendor, not from us. Their name is on the product. Their contact details are on their shop page. If you have a question about an order, a return or a delivery, it belongs to them, and you can reach them directly.

For vendors, having a shop here means running your own business on the internet without building one. You set up your catalogue, you decide your prices, you keep your customers, and we handle the infrastructure underneath - payments, order tracking, delivery quotes and the settlement of your share.

How a sale is split: you set your price, the customer pays a delivery charge calculated for the destination, and the vendor's share is sent to their own registered bank account through Paystack. Olid Stores retains a commission on the goods value, and keeps the delivery charge, which is what pays for delivery.

We review every shop before it opens, and every payout account is verified with the vendor's bank before any money can move. A suspended shop stops being visible to customers immediately, and its vendor keeps their own dashboard and their own records.

Olid Stores is a place for vendors to trade. The storefront is theirs."""

BANNER_TITLE = 'Olid Stores — a marketplace for independent vendors'

BANNER_BODY = """Every vendor here has their own shop, their own products and their own customers.

Browse the shops, open the one you like, and buy from them directly."""

STATS = [
    ('1', 'Vendor, one shop each'),
    ('100%', 'Independent sellers'),
    ('Direct', 'Your money goes to the vendor'),
    ('Secure', 'Every payout verified'),
]


def main():
    about, _ = SiteContent.objects.update_or_create(
        key='about', defaults={'title': ABOUT_TITLE, 'content': ABOUT_BODY},
    )
    banner, _ = SiteContent.objects.update_or_create(
        key='homepage_banner',
        defaults={
            'title': BANNER_TITLE,
            'content': BANNER_BODY,
            'homepage_stat1_value': STATS[0][0],
            'homepage_stat1_label': STATS[0][1],
            'homepage_stat2_value': STATS[1][0],
            'homepage_stat2_label': STATS[1][1],
            'homepage_stat3_value': STATS[2][0],
            'homepage_stat3_label': STATS[2][1],
            'homepage_stat4_value': STATS[3][0],
            'homepage_stat4_label': STATS[3][1],
            'announcement_text': (
                'Every shop on Olid Stores is run by its own vendor. '
                'Buyers deal with the vendor, not with us.'
            ),
            'announcement_bar_item1': 'Independent vendors, each with their own shop',
            'announcement_bar_item2': 'Vendor share settles straight to their bank account',
            'announcement_bar_item3': 'Every shop and payout verified before it opens',
        },
    )
    print('about page updated  :', about.title)
    print('homepage updated   :', banner.title)
    print('stats now          :', [f'{v} {l}' for v, l in STATS])


if __name__ == '__main__':
    main()