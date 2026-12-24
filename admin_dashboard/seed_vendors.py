"""Sample vendors: whole shops, with their own customers, orders and money.

The platform sample data used to be a single shop with 120 products in it, which
made the tenant layer impossible to look at: one vendor, one catalogue, and
nothing to prove that a shop only ever sees its own rows. This module seeds five
shops instead, and the point of every choice below is that some rule becomes
visible when you click through them.

What is varied deliberately, and why:

  * publication - one shop is opted out of the directory and one of the catalog,
    and they are different shops, because the two flags are independent. One shop
    is SUSPENDED while still opted in to both, and one is SUBMITTED (awaiting
    approval), which is the state the admin review queue exists for.
  * money - one shop has a ledger adjustment larger than its earned goods value,
    so its outstanding balance is negative. The ledger allows that on purpose
    (stores/ledger.py) and a seed that never showed one would hide the rule.
  * payout wiring - two shops carry a Paystack subaccount code and a split code.
    One was built at the current commission rate and one was not, so the
    stale-split badge has something to report. SPLIT_ENABLED is deliberately NOT
    set: these are display rows, and no money has moved.
  * isolation - a pool of customers is shared between shops, several of them buy
    from two or three different shops, and most buy from exactly one. Each
    vendor's customer page is therefore a different set of names, and the one
    thing they all have in common is a name that is missing from some other
    vendor's page.
  * delivery - each shop has its own base location and its own band ladder, so
    the same destination is priced differently by two shops.

Cleanup
-------
Everything a shop owns carries the usual ``is_sample`` flag, so the ordinary
delete-sample cycle already removes the catalogue, the orders, the payments and
the people. ``Store`` has no ``is_sample`` column and no schema change is
allowed here, so the shops themselves are keyed off an explicit slug prefix:

    SAMPLE_STORE_SLUG_PREFIX = 'sample-'

``purge_sample_stores()`` is the single place that knows that prefix, and both
callers go through it. Two things hang off a shop that the ``is_sample`` filters
do not reach: ``StoreAdjustment`` rows, which are deliberately append-only, and
``Activity`` rows, whose ``store`` is SET_NULL and would therefore be orphaned
rather than removed when the shop goes. Both are handled explicitly.

Everything is written through ``bulk_create`` and queryset ``.update()`` on
purpose. ``Product.save()`` fans out a Notification to every active user, and
``Order.save()`` notifies the customer and every admin and reverses stock on
cancellation. A seed that used the model API would write hundreds of rows the
delete routine cannot reach. The price of that choice is that slugs, order
numbers and timestamps are assigned here rather than by the models, which the
existing platform sample path already does.
"""

import hashlib
import io
import logging
import random
from collections import namedtuple
from datetime import timedelta
from decimal import Decimal

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import connection
from django.utils import timezone
from django.utils.text import slugify

logger = logging.getLogger(__name__)

#: The cleanup marker for a shop. See the module docstring: `Store` has no
#: is_sample column, so the slug prefix is what the delete routine keys off.
SAMPLE_STORE_SLUG_PREFIX = 'sample-'

#: Same password the platform sample customers already use.
SAMPLE_VENDOR_PASSWORD = 'samplepass123'

#: The order statuses a seeded order can be in, and how they are dealt out.
#: Cancelled is dealt out twice as often as anything else on purpose: it is the
#: status that has to be visible on every screen that filters by status.
STATUS_CYCLE = ['Pending', 'Processing', 'Shipped', 'Delivered', 'Completed', 'Cancelled', 'Cancelled']

PRODUCT_IMAGE_SIZE = (420, 420)

#: A stand-in for the order line shape `delivery.services.calculate` reads. It
#: only ever asks the line for its product, to find the largest size in the
#: order, and passing real OrderItems would mean inserting the order twice.
Line = namedtuple('Line', 'product')

STREETS = [
	'Market Road', 'Aba Road', 'Allen Avenue', 'Ikorodu Road', 'Awolowo Way',
	'Bode Thomas Street', 'Opebi Road', 'Ogunfeighbe Street', 'Adeniyi Jones',
	'Cement Road', 'Nnamdi Azikiwe Avenue', 'Unity Crescent', 'Old Yaba Road',
	'Herbert Macaulay Way', 'Broad Street', 'Akinremi Street', 'Moshood Abiola Way',
]


# --------------------------------------------------------------------------- #
# Customers
# --------------------------------------------------------------------------- #

#: The buyers shared between shops, as (username, first name, last name).
#:
#: The first fifteen are the usernames the platform sample data already creates,
#: so the same person appears in the platform's customer list and in one vendor's
#: customer list. The rest exist only for the vendor shops. A row is never
#: re-pointed at an existing user: a real account that happens to own one of
#: these usernames is left alone and simply not used as a sample buyer, which is
#: the same rule the platform path follows.
SHARED_BUYERS = [
	('adaobi.sample', 'Adaobi', 'Nwosu'),
	('emeka.sample', 'Chukwuemeka', 'Okafor'),
	('fatima.sample', 'Fatima', 'Bello'),
	('tunde.sample', 'Tunde', 'Bakare'),
	('ngozi.sample', 'Ngozi', 'Eze'),
	('ibrahim.sample', 'Ibrahim', 'Musa'),
	('funke.sample', 'Funke', 'Adeyemi'),
	('chioma.sample', 'Chioma', 'Okonkwo'),
	('emeka.i.sample', 'Emeka', 'Ibrahim'),
	('aisha.sample', 'Aisha', 'Mohammed'),
	('seun.sample', 'Oluwaseun', 'Adebayo'),
	('amina.sample', 'Amina', 'Yusuf'),
	('chinedu.sample', 'Chinedu', 'Eze'),
	('halima.sample', 'Halima', 'Abubakar'),
	('yemi.sample', 'Yemi', 'Oladipo'),
	('obinna.sample', 'Obinna', 'Nwankwo'),
	('yetunde.sample', 'Yetunde', 'Adeola'),
	('blaise.sample', 'Blaise', 'Okafor'),
	('gifty.sample', 'Gifty', 'Mensah'),
	('kelechi.sample', 'Kelechi', 'Nnaji'),
	('sandra.sample', 'Sandra', 'Eze'),
	('udo.sample', 'Udo', 'Ekong'),
	('nneka.sample', 'Nneka', 'Obi'),
	('musa.bello.sample', 'Musa', 'Bello'),
	('damilola.sample', 'Damilola', 'Akinyemi'),
	('grace.udoh.sample', 'Grace', 'Udoh'),
	('sunday.sample', 'Sunday', 'James'),
	('zainab.sample', 'Zainab', 'Tanko'),
	('tunde.ol.sample', 'Tunde', 'Olayinka'),
	('adaeze.n.sample', 'Adaeze', 'Nwachi'),
	('chidi.sample', 'Chidi', 'Okeke'),
	('blessing.sample', 'Blessing', 'Ibe'),
	('emmanuel.sample', 'Emmanuel', 'Ade'),
	('ruth.sample', 'Ruth', 'Eze'),
]


# --------------------------------------------------------------------------- #
# Shops
# --------------------------------------------------------------------------- #
#
# Catalogue tuples are (name, description, price, stock, reorder_level, size).
# A stock at or below its reorder level is deliberate: the vendor dashboard's
# low-stock panel and the admin drill-down's low-stock count are both driven by
# that comparison, so a seed with no low rows leaves both panels empty.

VENDOR_SEEDS = [
	{
		'key': 'harmony-farms',
		'name': 'Mama Nkechi Kitchen',
		'status': 'active',
		'tagline': 'Farm-fresh produce, picked the morning it reaches you',
		'about': (
			'We are a family farm on the road between Ikot Ekpene and Uyo. Everything '
			'we list was in a field this week: the leafy greens are cut to order in '
			'the early morning, and the eggs come from a flock of about four hundred '
			'laying birds. We do not buy from agents and resell, so when a crop is out '
			'of season the listing comes down rather than the price going up.'
		),
		'return_policy': (
			'Fresh produce that arrives wilted or damaged is replaced, no questions '
			'asked: send a photo on WhatsApp within 24 hours of delivery and we will '
			'bring a fresh basket the next time we are in your area. Non-perishable '
			'groceries can be returned unopened within seven days. We cannot take back '
			'anything that has been cut or cooked.'
		),
		'contact_email': 'hello@sample-harmonyfarms.example.com',
		'contact_phone': '08037412045',
		'social_links': {
			'instagram': 'https://instagram.com/sampleharmonyfarms',
			'facebook': 'https://facebook.com/sampleharmonyfarms',
		},
		'show_contact_email': True,
		'show_contact_phone': True,
		'show_social_links': True,
		'is_listed_in_directory': True,
		'is_listed_in_catalog': True,
		'owner': {
			'username': 'sample.vendor.harmony',
			'first_name': 'Adaeze',
			'last_name': 'Nwanchukwu',
			'email': 'harmonyfarms.sample@example.com',
			'phone': '08037412045',
		},
		'bank': {
			'bank_name': 'Access Bank',
			'bank_code': '044',
			'account_number': '0194785301',
			'account_holder_name': 'Adaeze Nwanchukwu',
		},
		# Display rows only. SPLIT_ENABLED stays off and nothing here calls
		# Paystack: the split was built at the rate in force today, so
		# is_split_stale() reports this shop as current.
		'payout': {
			'subaccount_code': 'ACCT_sample_harmony_sub1',
			'split_code': 'SPL_sample_harmony',
			'stale_rate_offset': None,
		},
		'terms': {'version': '1.2', 'days_ago': 214},
		'age_days': 214,
		'base': ('Akwa Ibom', 'Ikot Ekpene', 'Ikot Ekpene'),
		'categories': {
			'Vegetables': [
				('Okra Bunch, 1kg', 'Hand-picked okra cut this morning. Cook it whole, or boil and slice with fish.', 950, 120, 20, 'small'),
				('Fluted Pumpkin Leaves (Ugu), 1kg', 'Ugu tied in generous bundles. Excellent with egusi and ogiri.', 700, 95, 18, 'small'),
				('Waterleaf Bunch', 'Tender waterleaf, washed once so you do not have to.', 450, 160, 25, 'small'),
				('Fresh Spinach Leaf, 1kg', 'Baby spinach, cold-chain packed from the field fridge.', 1250, 40, 15, 'small'),
				('Green Pepper (Nungua), 1kg', 'Firm green peppers with no heat, in one-kilo bags.', 1800, 70, 15, 'small'),
				('Red Tomato Basket, 5kg', 'Six to eight kilos of field-ripe tomatoes in a ventilated crate.', 4500, 30, 8, 'large'),
				('Irish Potato Sack, 10kg', 'Washed ware potatoes. Hold for weeks in a cool room.', 9800, 22, 6, 'large'),
			],
			'Grains & Pulses': [
				('Ofada Rice, 25kg', 'Long-grain Ofada, milled in Abakaliki and bagged the week it ships.', 38500, 18, 4, 'large'),
				('Premium Garri, 25kg', 'Fermented cassava granules, sifted twice so it needs no second washing.', 21000, 26, 6, 'large'),
				('Painted Kidney Beans, 10kg', 'Nigerian cocoa bean, cleaned and sorted. Soaks in four hours.', 17500, 20, 5, 'medium'),
				('Yellow Palm Oil, 25L', 'Unbleached palm oil in a jerrycan, decanted in Warri.', 31000, 14, 4, 'large'),
				('Benniseed (Sesame), 10kg', 'Cleaned benniseed with a high oil content.', 14200, 24, 6, 'medium'),
				('White Soya Beans, 10kg', 'Whole soya beans for soy milk or gari.', 8900, 3, 10, 'medium'),
			],
			'Pantry & Spices': [
				('Dried Stockfish, 1kg', 'Whole dried stockfish, cleaned and sun-dried on site.', 18500, 4, 12, 'small'),
				('Ogiri (Fermented Locust Bean), 500g', 'Fermented for four days. Very strong, so start with a teaspoon.', 2400, 60, 12, 'small'),
				('Iru (Fermented Cassava), 400g', 'Sour fermented cassava paste for seasoning stews.', 1600, 55, 12, 'small'),
				('Fresh Ginger, 1kg', 'Pale, juicy rhizomes from our own harvest.', 3800, 45, 10, 'small'),
				('Scotch Bonnet Pepper, 500g', 'Small hot peppers. One goes a long way.', 4600, 28, 8, 'small'),
				('Garden Eggs (African Eggplant), 2kg', 'Firm round garden eggs for the stew pot.', 2300, 6, 12, 'small'),
			],
		},
		'buyers': [
			'adaobi.sample', 'tunde.sample', 'funke.sample', 'amina.sample',
			'halima.sample', 'obinna.sample', 'yetunde.sample', 'gifty.sample',
			'sandra.sample', 'udo.sample', 'nneka.sample', 'grace.udoh.sample',
			'sunday.sample', 'damilola.sample',
		],
		'browsers': ['emeka.sample', 'sandra.sample', 'nneka.sample'],
		'orders': 18,
		# How much of this shop's order volume falls in each of its own delivery
		# bands, in band order. Local deliveries dominate a fresh-produce shop;
		# a tailor travels much further.
		'band_weights': [0.35, 0.30, 0.20, 0.15],
		'destination_states': ['Akwa Ibom', 'Rivers', 'Lagos', 'Delta'],
		'courier_prefix': 'GFX',
		'note': 'The busiest sample shop, wired for payout at the current rate.',
	},
	{
		'key': 'lagos-tailor-house',
		'name': 'Aba Tailors & Co',
		'status': 'active',
		'tagline': 'Made-to-measure Ankara, aso oke and ready-to-wear',
		'about': (
			'Four tailors and two machinists working from a first-floor workshop in '
			'Ikeja. We have cut for weddings since 2009 and we still take fitting '
			'appointments in person. Everything is cut from cloth you can come and '
			'hold. Bring your measurements and we will tell you honestly if the cloth '
			'you picked is going to hang the way you want it to.'
		),
		'return_policy': (
			'Unworn pieces in original condition can be exchanged within fourteen days, '
			'or altered once free of charge within thirty. Fittings after the first are '
			'charged for, because the cloth has already been cut. Made-to-measure work '
			'is not returnable once it has been worn or altered.'
		),
		'contact_email': 'bookings@sample-lagostailorhouse.example.com',
		'contact_phone': '07051239876',
		'social_links': {'instagram': 'https://instagram.com/samplelagostailorhouse'},
		'show_contact_email': True,
		'show_contact_phone': False,
		'show_social_links': True,
		'is_listed_in_directory': True,
		# Opted out of the cross-shop catalog while still in the directory: the
		# two flags are independent, and this is the case that proves it.
		'is_listed_in_catalog': False,
		'owner': {
			'username': 'sample.vendor.tailor',
			'first_name': 'Bisi',
			'last_name': 'Afolabi',
			'email': 'lagostailorhouse.sample@example.com',
			'phone': '07051239876',
		},
		'bank': {
			'bank_name': 'Guaranty Trust Bank',
			'bank_code': '058',
			'account_number': '0142287709',
			'account_holder_name': 'Bisi Afolabi',
		},
		'payout': None,
		'terms': {'version': '1.2', 'days_ago': 96},
		'age_days': 96,
		'base': ('Lagos', 'Ikeja', 'Ikeja'),
		'categories': {
			'Ankara & Wax Prints': [
				('Ankara Maxi Dress, made to measure', 'Six yards, lined bodice, concealed zip. Four fittings included.', 68000, 6, 2, 'large'),
				('Adire Indigo Blouse & Wrapper', 'Hand-dyed adire from Abeokuta. Lined blouse, six-yard wrapper.', 47500, 5, 2, 'large'),
				('Wax Print Two-Piece Outfit', 'Simpler cut for everyday wear, same wax print as the dress.', 38500, 8, 3, 'medium'),
				('Kaftan & Trouser Set in Brocade', 'Full kaftan with matching trousers and hand-finished embroidery.', 112000, 3, 1, 'large'),
			],
			'Ready-to-Wear': [
				('Classic Poplin Shirt', 'Regular fit, mother-of-pearl buttons. Size goes in the order notes.', 18500, 14, 4, 'small'),
				('Slim-Fit Chinos Trouser', 'Cotton twill with a little stretch, hemmed to your measurement.', 22000, 11, 4, 'medium'),
				('Kids Party Outfit, ages 2-3', 'Two pieces. Send the child\'s measurements, not the age.', 24000, 6, 2, 'medium'),
			],
			'Wedding Attire': [
				('Beaded Bridal Gown, bespoke', 'Corseted and hand-beaded, including one fitting after final measurements.', 285000, 1, 2, 'large'),
				('Aso Oke Two-Piece Outfit', 'Traditional engagement wear in aso oke with a lace-trimmed blouse.', 95000, 4, 2, 'large'),
				('Senator Wears Set', 'Senator-style top and trousers in plain weave, lined.', 74000, 5, 2, 'large'),
			],
		},
		'buyers': [
			'adaobi.sample', 'chioma.sample', 'funke.sample', 'aisha.sample',
			'yetunde.sample', 'blaise.sample', 'kelechi.sample', 'nneka.sample',
			'adaeze.n.sample', 'zainab.sample', 'tunde.ol.sample',
		],
		'browsers': ['ngozi.sample', 'emeka.sample', 'udo.sample', 'grace.udoh.sample'],
		'orders': 12,
		'band_weights': [0.20, 0.45, 0.35],
		'destination_states': ['Lagos', 'Lagos', 'Ogun', 'Delta'],
		'courier_prefix': 'LTH',
		'note': 'Opted out of the platform catalog, still in the shop directory.',
	},
	{
		'key': 'ojota-naturals',
		'name': 'Ojota Herbal Care',
		'status': 'active',
		'tagline': 'Unrefined African body care, made in small batches',
		'about': (
			'We make everything in a workshop behind Ojota market: shea from northern '
			'cooperative members, black soap cured for six weeks, baobab fruit opened '
			'by hand. Nothing is bleached or perfumed to hide what it is. Because the '
			'batches are small a product can be out of stock for a fortnight at a time '
			'while the next cure finishes, and we would rather show an honest "back '
			'soon" than ship something stored for a year.'
		),
		'return_policy': (
			'If a product irritates your skin, stop using it and message us with the '
			'batch number printed on the jar. We refund it in full, opened or not, and '
			'we would like to know why it went wrong. Unused items can be returned '
			'within fourteen days. We do not restock returned opened jars.'
		),
		'contact_email': 'care@sample-ojotanaturals.example.com',
		'contact_phone': '08160233470',
		'social_links': {
			'instagram': 'https://instagram.com/sampleojotanaturals',
			'x': 'https://x.com/sampleojotanaturals',
		},
		'show_contact_email': True,
		'show_contact_phone': False,
		'show_social_links': True,
		# Hidden from the directory, listed in the catalog: the reverse of the
		# tailor's choice, so both directions exist in the sample set.
		'is_listed_in_directory': False,
		'is_listed_in_catalog': True,
		'owner': {
			'username': 'sample.vendor.ojota',
			'first_name': 'Temitope',
			'last_name': 'Ajayi',
			'email': 'ojotanaturals.sample@example.com',
			'phone': '08160233470',
		},
		'bank': {
			'bank_name': 'Union Bank',
			'bank_code': '063',
			'account_number': '0118994423',
			'account_holder_name': 'Temitope Ajayi',
		},
		# A split group built at an older commission rate. is_split_stale() will
		# flag this shop, which is the alert the vendor payments page renders.
		'payout': {
			'subaccount_code': 'ACCT_sample_ojota_sub2',
			'split_code': 'SPL_sample_ojota',
			'stale_rate_offset': Decimal('-3.00'),
		},
		'terms': {'version': '1.1', 'days_ago': 158},
		'age_days': 158,
		'base': ('Lagos', 'Lagos Mainland', 'Yaba'),
		'categories': {
			'Body Care': [
				('Raw African Black Soap, 250g', 'Uncut bar cured six weeks. Keep it dry between uses.', 2800, 40, 12, 'small'),
				('Shea Butter & Black Soap Bar', 'Shea whipped through our own black soap. Good for hands and elbows.', 3400, 28, 10, 'small'),
				('Turmeric & Sandalwood Body Scrub, 200g', 'Scrubs and leaves a faint oil finish, so it does not leave you dry.', 3900, 22, 8, 'small'),
				('Kojobo Face Cream, 50g', 'Kojobo butter is close to human skin oil. A little goes a long way.', 5600, 5, 9, 'small'),
			],
			'Hair & Scalp': [
				('Rosemary & Coconut Hair Oil, 120ml', 'Infused for three weeks. Use on the scalp, not the ends.', 5200, 24, 8, 'small'),
				('Neem & Lemon Scalp Wash, 300ml', 'Foams low and smells sharp. For an itchy scalp.', 4400, 6, 11, 'small'),
				('Shea Butter Leave-In, 180ml', 'Water-based, so it will not flatten fine hair.', 6100, 14, 6, 'medium'),
			],
			'Herbal Teas & Tonics': [
				('Zobo Drink Mix, 1kg', 'Hibiscus, ginger and pineapple, already ground. Brews dark.', 4800, 32, 10, 'small'),
				('Bitter Leaf & Ginger Tea, 500g', 'Very bitter, as it should be. Two spoons in a flask of water.', 3600, 26, 10, 'small'),
				('Moringa Leaf Powder, 200g', 'Milled fine enough to stir into pap or ogbono soup.', 3200, 21, 8, 'small'),
				('Hibiscus, Lime & Ginger, 500g', 'The sweet version, for people who will not drink the bitter one.', 4100, 18, 8, 'small'),
				('Baobab Powder, 300g', 'High fibre and very sour. Start with half a spoonful.', 3300, 4, 9, 'small'),
			],
		},
		'buyers': [
			'tunde.sample', 'chioma.sample', 'ngozi.sample', 'aisha.sample',
			'yemi.sample', 'gifty.sample', 'kelechi.sample', 'udo.sample',
			'musa.bello.sample', 'grace.udoh.sample', 'sunday.sample',
			'zainab.sample', 'tunde.ol.sample',
		],
		'browsers': ['ibrahim.sample', 'emeka.sample', 'yetunde.sample', 'sandra.sample'],
		'orders': 15,
		'band_weights': [0.15, 0.30, 0.35, 0.20],
		'destination_states': ['Lagos', 'Ogun', 'Rivers', 'Anambra', 'Kano'],
		'courier_prefix': 'OJN',
		'note': 'Hidden from /shops/ on purpose, and carries a stale split group.',
	},
	{
		'key': 'sunrise-fresh-mart',
		'name': 'Sunrise Mini Mart',
		'status': 'suspended',
		'tagline': 'Household and breakfast essentials, same-day in Warri',
		'about': (
			'A neighbourhood mart in Ekpan that has been serving the same streets for '
			'nine years. We are currently suspended while we work through a backlog of '
			'orders we did not deliver. Existing customers are refunded on request, and '
			'we will reopen once we can hold to our own promise again.'
		),
		'return_policy': (
			'Unopened items in original packaging can be returned within seven days. '
			'Perishables cannot be returned. Refunds are processed within three working '
			'days of an order being confirmed as undelivered.'
		),
		'contact_email': 'help@sample-sunrisefreshmart.example.com',
		'contact_phone': '08058901234',
		'social_links': {},
		'show_contact_email': False,
		'show_contact_phone': False,
		'show_social_links': False,
		# Still opted in to both listings, and absent from them anyway: the status
		# is the gate, and this is the shop that proves the status wins.
		'is_listed_in_directory': True,
		'is_listed_in_catalog': True,
		'owner': {
			'username': 'sample.vendor.sunrise',
			'first_name': 'Emeka',
			'last_name': 'Uzoma',
			'email': 'sunrisefreshmart.sample@example.com',
			'phone': '08058901234',
		},
		'bank': {
			'bank_name': 'Zenith Bank',
			'bank_code': '057',
			'account_number': '0288441902',
			'account_holder_name': 'Emeka Uzoma',
		},
		'payout': {
			'subaccount_code': 'ACCT_sample_sunrise_sub3',
			'split_code': 'SPL_sample_sunrise',
			'stale_rate_offset': None,
		},
		'terms': {'version': '1.2', 'days_ago': 311},
		'age_days': 311,
		'base': ('Delta', 'Uvwie', 'Ekpan'),
		'suspension': {
			'after_days': 26,
			'note': (
				'Suspended after 14 complaints of orders paid for but not delivered '
				'in three weeks. Reopening once the backlog is cleared.'
			),
		},
		'categories': {
			'Drinks & Beverages': [
				('Table Water, 75cl, pack of 12', 'Bottled in Epokwa.', 2400, 60, 15, 'large'),
				('Milo Tin, 400g', 'Original tin. We buy full cartons and break them up.', 7800, 22, 8, 'small'),
				('Bottled Malt, 60cl, pack of 6', 'Good for a party, bad on its own.', 3600, 34, 10, 'medium'),
				('Fruit Juice, 1L', 'Pineapple or orange, chilled concentrate.', 2900, 4, 9, 'medium'),
			],
			'Household': [
				('Naphtha Soap, pack of 12', 'Laundry bars, the ones that work on grease.', 2100, 45, 12, 'medium'),
				('Black Fly Spray, 400ml', 'Keep it away from food. One can covers a kitchen.', 1900, 3, 10, 'small'),
				('Cellophane Wrap, 20m', 'Two rolls.', 1600, 26, 10, 'small'),
				('Bin Liners, pack of 30', 'Heavy duty, 50 micron.', 2700, 30, 10, 'medium'),
			],
			'Breakfast': [
				('Cornflakes, 500g', 'Everyday brand, the one that is actually on the shelf.', 4200, 24, 8, 'small'),
				('Oat Flour, 1kg', 'For akara and pap that does not taste of oats.', 5400, 17, 6, 'small'),
				('Wheat Flour, 50kg', 'A full bag. Arrange a pickup; it does not fit on a bike.', 48000, 1, 3, 'large'),
			],
		},
		'buyers': [
			'adaobi.sample', 'ibrahim.sample', 'emeka.sample', 'seun.sample',
			'chinedu.sample', 'obinna.sample', 'sandra.sample', 'musa.bello.sample',
			'damilola.sample', 'grace.udoh.sample',
		],
		'browsers': ['halima.sample', 'yemi.sample', 'blaise.sample'],
		'orders': 11,
		'band_weights': [0.60, 0.40],
		'destination_states': ['Delta'],
		'courier_prefix': 'SFM',
		# The one shop whose outstanding balance is pushed negative: the platform
		# is merchant of record for chargebacks, and this is the shop that has
		# been eating them.
		'negative_balance': True,
		'note': 'Suspended, so absent from /shops/ and /catalog/ despite being opted in to both.',
	},
	{
		'key': 'ember-pottery-studio',
		'name': 'Lekki Ceramics Studio',
		'status': 'submitted',
		'tagline': 'Wheel-thrown clay for the kitchen and the sitting room',
		'about': (
			'I throw and fire everything myself in a two-room studio in Enugu. The clay '
			'comes from a bank near Anyigba and the glazes are mixed from ash, sand and '
			'iron in the kiln log. A side plate is not exactly like the one beside it, '
			'and it is not going to be. Every piece is food safe and goes in the oven, '
			'the microwave and the dishwasher.'
		),
		'return_policy': (
			'Anything can be returned within fourteen days for a full refund, including '
			'pieces you have used, because clay that behaves badly under heat is my '
			'fault and not yours. Breakages in transit are replaced on the next delivery '
			'wherever you are on the mainland.'
		),
		'contact_email': 'studio@sample-emberpottery.example.com',
		'contact_phone': '08065554120',
		'social_links': {'instagram': 'https://instagram.com/sampleemberpottery'},
		'show_contact_email': True,
		'show_contact_phone': True,
		'show_social_links': False,
		'is_listed_in_directory': False,
		'is_listed_in_catalog': False,
		'owner': {
			'username': 'sample.vendor.ember',
			'first_name': 'Ngozi',
			'last_name': 'Chukwu',
			'email': 'emberpottery.sample@example.com',
			'phone': '08065554120',
		},
		'bank': {
			'bank_name': 'First Bank',
			'bank_code': '011',
			'account_number': '3041120987',
			'account_holder_name': 'Ngozi Chukwu',
		},
		'payout': None,
		# Awaiting approval: no terms accepted, and no sales, because a shop that
		# is not live cannot be checked out. That empty order list is the honest
		# state of a shop sitting in the review queue.
		'terms': None,
		'age_days': 9,
		'base': ('Enugu', 'Enugu North', 'Enugu'),
		'categories': {
			'Cookware': [
				('Stoneware Casserole Set with Lid', 'Serves six. Oven safe to 220 degrees.', 34000, 6, 2, 'large'),
				('Tea Set in Brown Clay, 7-piece', 'Teapot, six cups, one tray, glazed in iron brown.', 28000, 5, 2, 'large'),
				('Hand-thrown Dinner Plates, set of 4', 'Twenty-two centimetres, stacks in a standard cupboard.', 21000, 2, 4, 'large'),
				('Baked Serving Dish, oval', 'One and a half litres. The one we use for rice at home.', 16500, 7, 3, 'large'),
				('Deep Dinner Plate, set of 2', 'Twenty-six centimetres, for food that needs room.', 11500, 10, 4, 'medium'),
			],
			'Decor': [
				('Terracotta Vase, Tall', 'Fifty-two centimetres, unglazed outside so it breathes.', 12500, 2, 4, 'large'),
				('Locally Made Serving Bowl', 'Wide and shallow, for a jollof rice that feeds people.', 9800, 11, 3, 'medium'),
				('Straight-sided Mug, set of 4', 'Holds a proper cup of coffee. Handle fits every finger.', 8500, 9, 4, 'medium'),
				('Incense Holder, small', 'Three holes, a candle that fits it is under three inches.', 3200, 14, 6, 'small'),
				('Coat of Beeswax, 200g', 'From the Emuwa cooperative. Smells like cut hay.', 4500, 8, 4, 'small'),
			],
		},
		'buyers': [],
		# Nobody has bought from this shop, because a shop that is not live cannot
		# be checked out of. It does have interest though: the vendor activity
		# feed separates buyers from anonymous interest, and a young shop is all
		# interest and no buyers.
		'browsers': ['blaise.sample', 'kelechi.sample', 'sandra.sample', 'udo.sample', 'yemi.sample'],
		'orders': 0,
		'band_weights': [],
		'destination_states': ['Enugu'],
		'courier_prefix': 'EMP',
		'note': 'Awaiting approval: catalogue uploaded, nothing sold yet.',
	},
    {
        'key': 'ogun-fresh-mart',
        'name': 'Ogun Fresh Mart',
        'status': 'approved',
        'tagline': 'Fresh produce and staples from Ogun state farms',
        'about': (
            'We source directly from smallholder farms in Ogun state. '
            'Tomatoes, peppers, and vegetables are harvested weekly and delivered '
            'within 24 hours of picking. We do not use preservatives or artificial '
            'ripening agents.'
        ),
        'return_policy': (
            'Produce that arrives wilted or damaged is replaced, no questions asked: '
            'send a photo on WhatsApp within 24 hours of delivery and we will bring a '
            'fresh basket the next time we are in your area. Non-perishable groceries '
            'can be returned unopened within seven days.'
        ),
        'contact_email': 'hello@sample-ogunfreshmart.example.com',
        'contact_phone': '08055550123',
        'social_links': {
            'instagram': 'https://instagram.com/sampleogunfreshmart',
            'facebook': 'https://facebook.com/sampleogunfreshmart',
        },
        'show_contact_email': True,
        'show_contact_phone': True,
        'show_social_links': True,
        'is_listed_in_directory': True,
        'is_listed_in_catalog': True,
        'owner': {
            'username': 'sample.vendor.ogunfresh',
            'first_name': 'Taiwo',
            'last_name': 'Oladeinde',
            'email': 'ogunfresh.sample@example.com',
            'phone': '08055550123',
        },
        'bank': {
            'bank_name': 'Access Bank',
            'bank_code': '044',
            'account_number': '0201123456',
            'account_holder_name': 'Taiwo Oladeinde',
        },
        'payout': {
            'subaccount_code': 'ACCT_sample_ogunfresh_sub1',
            'split_code': 'SPL_sample_ogunfresh',
            'stale_rate_offset': None,
        },
        'terms': {'version': '1.2', 'days_ago': 180},
        'age_days': 180,
        'base': ('Ogun', 'Abeokuta South', 'Abeokuta'),
        'categories': {
            'Vegetables': [
                ('Tomato Bulk, 5kg', 'Ripe red tomatoes, freshly harvested.', 1200, 45, 10, 'large'),
                ('Pepper Mix, 500g', 'Assorted sweet and hot peppers.', 800, 30, 8, 'small'),
                ('Okra, 1kg', 'Fresh okra, hand-picked this morning.', 1500, 25, 6, 'medium'),
                ('Eggplant, 1kg', 'Purple glossy eggplant, firm and shiny.', 1000, 20, 5, 'medium'),
            ],
            'Grains & Pulses': [
                ('Rice, 5kg', 'Local parboiled rice, aged for better flavor.', 3500, 30, 8, 'large'),
                ('Garri, 5kg', 'Freshly grated and fermented garri.', 2500, 35, 7, 'large'),
            ],
        },
        'buyers': ['adaobi.sample', 'tunde.sample', 'funke.sample'],
        'browsers': ['emeka.sample', 'sandra.sample'],
        'orders': 12,
        'band_weights': [0.4, 0.3, 0.2, 0.1],
        'destination_states': ['Ogun', 'Lagos', 'Oyo'],
        'courier_prefix': 'GFX',
        'note': 'Approved vendor with payout details wired to Paystack.',
    },
    {
        'key': 'lagos-tailor-house-two',
        'name': 'Lagos Tailor House Two',
        'status': 'submitted',
        'tagline': 'Made-to-measure fashion, second location',
        'about': (
            'Expanding our Ikeja workshop to serve customers on the Island. '
            'We specialize in Ankara, lace, and ready-to-wear with express '
            'fittings available.'
        ),
        'return_policy': (
            'Unworn pieces in original condition can be exchanged within fourteen days, '
            'no questions asked.'
        ),
        'contact_email': 'bookings@sample-lagostailortwo.example.com',
        'contact_phone': '07055550124',
        'social_links': {'instagram': 'https://instagram.com/samplelagostailortwo'},
        'show_contact_email': False,
        'show_contact_phone': False,
        'show_social_links': True,
        'is_listed_in_directory': True,
        'is_listed_in_catalog': False,
        'owner': {
            'username': 'sample.vendor.lagot2',
            'first_name': 'Chinedu',
            'last_name': 'Eze',
            'email': 'lagostailortwo.sample@example.com',
            'phone': '07055550124',
        },
        'bank': None,
        'payout': None,
        'terms': {'version': '1.2', 'days_ago': 30},
        'age_days': 30,
        'base': ('Lagos', 'Eti-Osa', 'Victoria Island'),
        'categories': {
            'Ready-to-Wear': [
                ('Ankara Maxi Dress', 'Six yards, lined bodice.', 65000, 4, 2, 'large'),
            ],
        },
        'buyers': ['chioma.sample', 'funke.sample'],
        'browsers': ['ngozi.sample'],
        'orders': 8,
        'band_weights': [0.5, 0.3, 0.2],
        'destination_states': ['Lagos'],
        'courier_prefix': 'LTH',
        'note': 'Submitted for approval: catalogue uploaded, awaiting review.',
    },
    {
        'key': 'ibo-organic-farms',
        'name': 'Ibo Organic Farms',
        'status': 'draft',
        'tagline': 'Organic vegetables and herbs from the East',
        'about': (
            'We are transitioning to fully organic methods. Currently half our '
            'plot is pesticide-free. Sign up to be notified when we launch.'
        ),
        'return_policy': (
            'If a product irritates your skin, message us with the batch number. '
            'We refund it in full, opened or not.'
        ),
        'contact_email': 'care@sample-iboorganic.example.com',
        'contact_phone': '08155550125',
        'social_links': {},
        'show_contact_email': False,
        'show_contact_phone': False,
        'show_social_links': False,
        'is_listed_in_directory': False,
        'is_listed_in_catalog': False,
        'owner': {
            'username': 'sample.vendor.iboorganic',
            'first_name': 'Chiamaka',
            'last_name': 'Nwosu',
            'email': 'iboorganic.sample@example.com',
            'phone': '08155550125',
        },
        'bank': None,
        'payout': None,
        'terms': None,
        'age_days': 7,
        'base': ('Abia', 'Umuahia North', 'Umuahia'),
        'categories': {
            'Vegetables': [
                ('Ugwu Leaves, 1kg', 'Tender ugwu, washed once.', 600, 50, 10, 'small'),
            ],
        },
        'buyers': [],
        'browsers': [],
        'orders': 0,
        'band_weights': [],
        'destination_states': [],
        'courier_prefix': '',
        'note': 'Draft: catalogue being prepared, no orders yet.',
    },
    {
        'key': 'rivers-spice-traders',
        'name': 'Rivers Spice Traders',
        'status': 'draft',
        'tagline': 'Premium spices and seasonings from Rivers state',
        'about': (
            'We import authentic African spices direct from the source. '
            'Currently building supplier relationships for sustained flow.'
        ),
        'return_policy': (
            'Products are non-returnable per health regulations. All sales are final.'
        ),
        'contact_email': 'trading@sample-riverspice.example.com',
        'contact_phone': '08055550126',
        'social_links': {'x': 'https://x.com/sampleRiversSpice'},
        'show_contact_email': False,
        'show_contact_phone': False,
        'show_social_links': False,
        'is_listed_in_directory': False,
        'is_listed_in_catalog': False,
        'owner': {
            'username': 'sample.vendor.riversspice',
            'first_name': 'Osondu',
            'last_name': 'Okoye',
            'email': 'riverspice.sample@example.com',
            'phone': '08055550126',
        },
        'bank': None,
        'payout': None,
        'terms': None,
        'age_days': 3,
        'base': ('Rivers', 'Port Harcourt', 'Port Harcourt'),
        'categories': {
            'Spices': [
                ('Palm Oil, 1L', 'Red palm oil, fresh harvest.', 2500, 40, 8, 'large'),
                ('Ground Cayenne, 100g', 'Very hot ground cayenne pepper.', 1500, 60, 10, 'small'),
            ],
        },
        'buyers': [],
        'browsers': [],
        'orders': 0,
        'band_weights': [],
        'destination_states': [],
        'courier_prefix': '',
        'note': 'Draft: supplier relationships being finalized.',
    },
    {
        'key': 'kano-leather-workshop',
        'name': 'Kano Leather Workshop',
        'status': 'draft',
        'tagline': 'Handcrafted leather goods from Kano',
        'about': (
            'We craft bags, belts, and shoes using traditional Kano techniques. '
            'Every piece is made to order. Allow 3-4 weeks for delivery.'
        ),
        'return_policy': (
            'If a defect is found within 14 days, we will repair or replace. '
            'Custom orders are non-refundable.'
        ),
        'contact_email': 'hello@sample-kanaleather.example.com',
        'contact_phone': '08055550127',
        'social_links': {'x': 'https://x.com/sampleKanoLeather'},
        'show_contact_email': False,
        'show_contact_phone': False,
        'show_social_links': False,
        'is_listed_in_directory': False,
        'is_listed_in_catalog': False,
        'owner': {
            'username': 'sample.vendor.kanaleather',
            'first_name': 'Fatima',
            'last_name': 'Abubakar',
            'email': 'kanaleather.sample@example.com',
            'phone': '08055550127',
        },
        'bank': None,
        'payout': None,
        'terms': None,
        'age_days': 1,
        'base': ('Kano', 'Kano Municipal', 'Kano'),
        'categories': {
            'Leather Goods': [
                ('Handcrafted Belt', 'Genuine leather, hand-stitched.', 8500, 10, 3, 'medium'),
                ('Travel Bag', 'Full-grain leather travel bag.', 18000, 5, 2, 'large'),
            ],
        },
        'buyers': [],
        'browsers': [],
        'orders': 0,
        'band_weights': [],
        'destination_states': [],
        'courier_prefix': '',
        'note': 'Draft: workshop set up, first collection pending.',
    },
]


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def _money(value):
	return Decimal(str(value)).quantize(Decimal('0.01'))


def _slug(value):
	return slugify(value)[:80]


def product_image(product_name, store_slug, product_slug):
	"""A small deterministic placeholder image for one sample product.

	Real image files, because a catalogue of grey placeholders does not tell you
	whether the card layout survives a photo. Deterministic per name, and the
	previous copy is deleted first, so running populate twice overwrites the same
	file rather than accumulating copies.
	"""
	try:
		from PIL import Image, ImageDraw, ImageFont
	except ImportError:  # pragma: no cover - Pillow is a hard dependency
		return None

	digest = hashlib.sha1(f'{store_slug}:{product_name}'.encode('utf-8')).digest()
	base = (60 + digest[0] % 150, 60 + digest[1] % 150, 60 + digest[2] % 150)
	width, height = PRODUCT_IMAGE_SIZE
	image = Image.new('RGB', PRODUCT_IMAGE_SIZE, base)
	draw = ImageDraw.Draw(image)

	# A lighter diagonal, so two cards are distinguishable from each other at a
	# glance in a grid.
	draw.polygon(
		[(0, height), (width, 0), (width, height * 0.35), (0, height)],
		fill=tuple(min(255, channel + 55) for channel in base),
	)
	initials = ''.join(word[0] for word in product_name.split()[:2]).upper() or 'A'
	font = None
	try:
		font = ImageFont.load_default(size=int(height * 0.22))
	except TypeError:  # pragma: no cover - older Pillow has no size argument
		font = ImageFont.load_default()
	draw.text(
		(width // 2, int(height * 0.44)), initials,
		fill=(255, 255, 255), font=font, anchor='mm',
	)

	buffer = io.BytesIO()
	image.save(buffer, format='JPEG', quality=70, optimize=True)
	image.close()

	# Product.image uploads under 'products/', so the name here is relative to
	# that: the file lands at products/sample/<shop>/<product>.jpg.
	name = f'sample/{store_slug}/{product_slug}.jpg'
	if default_storage.exists(name):
		default_storage.delete(name)
	return ContentFile(buffer.getvalue(), name=name)


def sample_buyer(User, username, first_name, last_name):
	"""The sample user for one buyer username, created if needed.

	Returns None when the username belongs to a real, non-sample account: a real
	customer must never be turned into a sample row, and the shop simply goes
	without that buyer. This is the same rule the platform path follows.
	"""
	user = User.objects.filter(username=username).first()
	if user is not None:
		return user if user.is_sample else None

	user = User(
		username=username,
		email=f'{username}@example.com',
		first_name=first_name,
		last_name=last_name,
		role='customer',
		is_sample=True,
		email_verified=True,
		phone_verified=True,
	)
	user.set_password(SAMPLE_VENDOR_PASSWORD)
	user.save()
	return user


def _prepare_delivery(store, seed):
	"""Give the shop its own delivery origin, bands and availability.

	A new vendor inherits the platform's band ladder and base location through
	``StoreDeliverySettings.for_store``, which is exactly what happens on real
	signup. Two things are then made this shop's own, because a vendor that only
	ever delivers inside its own town would price a Lagos customer wrongly:

	  * the base location the bands are measured from;
	  * which of its bands it actually serves, which is what makes an order
	    priceable instead of being refused at checkout.
	"""
	from delivery.models import StoreDeliveryBand, StoreDeliverySettings

	base_state, base_lga, base_city = seed['base']
	delivery = StoreDeliverySettings.for_store(store)
	delivery.base_state = base_state
	delivery.base_lga = base_lga
	delivery.base_city = base_city
	delivery.base_latitude = None
	delivery.base_longitude = None
	delivery.save()

	served = len(seed.get('band_weights') or [])
	for index, band in enumerate(StoreDeliveryBand.objects.filter(store=store).order_by('sort_order', 'id')):
		if index < served and not band.is_available:
			band.is_available = True
			band.save(update_fields=['is_available'])


def _destination_buckets(store, states, rng):
	"""Real delivery destinations, bucketed by the band this shop prices them at.

	Read out of the delivery tables rather than hardcoded, because a hardcoded
	(state, LGA) pair silently becomes unpriceable the moment the location data
	moves, and an order with no delivery fee hides that.
	"""
	from delivery.models import DeliveryLocation
	from delivery.services import find_band

	bands = list(store.delivery_bands.order_by('sort_order', 'id'))
	if not bands:
		return {}, bands

	candidates = list(
		DeliveryLocation.objects
		.filter(state__in=states)
		.exclude(latitude=None)
		.exclude(longitude=None)
		.order_by('id')
	)
	if not candidates:
		return {}, bands

	# Sampled rather than ordered randomly in SQL, so the same seed produces the
	# same destinations on every run.
	sampled = rng.sample(candidates, min(36, len(candidates)))

	buckets = {}
	for location in sampled:
		band = find_band(store, location)
		if band is None or not band.is_available:
			continue
		buckets.setdefault(band.pk, []).append(location)
	return buckets, bands


def _pick_destination(buckets, bands, weights, rng):
	"""One (location, band) pair, weighted towards the bands this shop serves."""
	choices = [
		band for band, weight in zip(bands, weights)
		if weight and buckets.get(band.pk)
	]
	if not choices:
		return None, None
	band = rng.choices(choices, weights=[weight for weight in weights[:len(choices)]], k=1)[0]
	return rng.choice(buckets[band.pk]), band


def _ledger_actor():
	"""A real, non-sample user to own the ledger adjustments.

	The adjustment's actor is PROTECT and every sample user is deleted by the
	delete routine, so a sample user can never be the actor or the shop could not
	be removed afterwards.
	"""
	from django.contrib.auth import get_user_model

	from stores.utils import get_default_store

	User = get_user_model()
	actor = User.objects.filter(is_superuser=True, is_sample=False).order_by('pk').first()
	if actor is not None:
		return actor
	return get_default_store().owner


# --------------------------------------------------------------------------- #
# Removal
# --------------------------------------------------------------------------- #

def _raw_delete_where(model, where_sql, params):
	"""Delete rows by raw SQL, returning the row count.

	Two models in this app refuse deletion through the ORM on purpose:
	``StoreAdjustment`` and ``VendorMessage``, both of which raise TypeError from
	their append-only managers. That guard exists to stop somebody quietly
	rewriting a ledger entry or an audit trail, and the sample tool is not that:
	its whole job is to create rows and take them away again. So the cleanup
	route is raw SQL, and every call site is restricted to rows belonging to the
	seeded shops - which is what keeps this from being a general-purpose escape
	hatch against the append-only rule.
	"""
	table = model._meta.db_table
	with connection.cursor() as cursor:
		cursor.execute(f'DELETE FROM {table} WHERE {where_sql}', list(params))
		return cursor.rowcount


def sample_store_ids():
	"""Primary keys of every seeded shop, or an empty list."""
	from stores.models import Store

	return list(
		Store.objects
		.filter(slug__startswith=SAMPLE_STORE_SLUG_PREFIX)
		.values_list('pk', flat=True)
	)


def purge_sample_store_rows():
	"""Remove the rows a seeded shop owns that carry no is_sample flag.

	Everything here has to happen BEFORE the shop itself is deleted, or rather
	before the shop's orders are deleted, which is earlier still:

	  * A ledger adjustment holds a PROTECT reference to its order, so the
	    orders cannot be deleted while one exists.
	  * A vendor chat thread holds a PROTECT reference to the shop, and every
	    message in it holds one to the thread. Nobody has to have created these
	    deliberately - opening the admin's vendor inbox and messaging a sample
	    shop is enough to wedge every later delete.
	  * An activity row holds a SET_NULL reference to its shop, so it survives
	    the shop and would then sit on the platform feed with no shop attached.

	Returns the counts removed, for the caller to merge into its summary.
	"""
	from stores.models import StoreAdjustment, VendorConversation, VendorMessage
	from users.models_activity import Activity

	store_ids = sample_store_ids()
	if not store_ids:
		return {}

	# StoreAdjustment and VendorMessage are append-only, so these are raw SQL
	# deletes; see _raw_delete_where for why that is acceptable here and
	# nowhere else.
	ledger_adjustments = _raw_delete_where(
		StoreAdjustment,
		'store_id IN ({})'.format(', '.join(['%s'] * len(store_ids))),
		store_ids,
	)

	thread_ids = list(
		VendorConversation.objects
		.filter(store_id__in=store_ids)
		.values_list('pk', flat=True)
	)
	conversations = 0
	if thread_ids:
		conversations += _raw_delete_where(
			VendorMessage,
			'conversation_id IN ({})'.format(', '.join(['%s'] * len(thread_ids))),
			thread_ids,
		)
		conversations += VendorConversation.objects.filter(pk__in=thread_ids).delete()[0]

	return {
		'ledger_adjustments': ledger_adjustments,
		'vendor_conversations': conversations,
		'activities': Activity.objects.filter(store_id__in=store_ids).delete()[0],
	}


def purge_sample_stores(delete_attached_rows=False):
	"""Delete the seeded shops, and optionally everything hanging off them.

	``delete_attached_rows`` is for repopulating. The delete-sample cycle removes
	every ``is_sample`` row itself and only needs the shops gone, which is why the
	full sweep is opt-in here: a category cannot be deleted while it still holds a
	product (``Product.category`` is PROTECT), and ``Order.store``,
	``PaymentTransaction.store`` and ``StoreAdjustment.store`` are all PROTECT, so
	the shops themselves cannot be deleted before their own rows are.

	Returns counts for the models handled here, for the caller to merge into its
	own summary.
	"""
	from orders.models import Order, OrderItem, PaymentTransaction
	from products.models import Category, Product
	from stores.models import Store
	from users.models_activity import Activity

	store_ids = sample_store_ids()
	if not store_ids:
		return {}

	summary = {'stores': len(store_ids)}

	if delete_attached_rows:
		summary.update(purge_sample_store_rows())
		summary['payments'] = PaymentTransaction.objects.filter(store_id__in=store_ids).delete()[0]
		summary['order_items'] = OrderItem.objects.filter(order__store_id__in=store_ids).delete()[0]
		summary['orders'] = Order.objects.filter(store_id__in=store_ids).delete()[0]
		summary['products'] = Product.objects.filter(store_id__in=store_ids).delete()[0]
		summary['categories'] = Category.objects.filter(store_id__in=store_ids).delete()[0]

	# Memberships, delivery bands, delivery settings and status events all
	# cascade from the shop. Vendor conversations are PROTECT, which is one more
	# reason nothing here creates any.
	Store.objects.filter(pk__in=store_ids).delete()
	return summary


# --------------------------------------------------------------------------- #
# Seeding
# --------------------------------------------------------------------------- #

def _create_store(seed, User):
	"""One shop, its owner, and the owner's membership."""
	from stores.ledger import current_commission_rate
	from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus, StoreStatusEvent

	owner_spec = seed['owner']
	owner = sample_buyer(User, owner_spec['username'], owner_spec['first_name'], owner_spec['last_name'])
	if owner is None:
		return None

	# A vendor account is not a customer account with extra steps: role stays
	# 'customer' exactly as on the real signup path, and all vendor authority
	# comes from the membership below.
	owner.email = owner_spec['email']
	owner.phone = owner_spec['phone']
	owner.save(update_fields=['email', 'phone'])

	store = Store(
		name=seed['name'],
		slug=f'{SAMPLE_STORE_SLUG_PREFIX}{seed["key"]}',
		owner=owner,
		status=getattr(StoreStatus, seed['status'].upper()),
		tagline=seed['tagline'],
		about=seed['about'],
		description=seed['about'],
		return_policy=seed['return_policy'],
		contact_email=seed['contact_email'],
		contact_phone=seed['contact_phone'],
		social_links=seed['social_links'],
		show_contact_email=seed['show_contact_email'],
		show_contact_phone=seed['show_contact_phone'],
		show_social_links=seed['show_social_links'],
		is_listed_in_directory=seed['is_listed_in_directory'],
		is_listed_in_catalog=seed['is_listed_in_catalog'],
	)
	payout = seed.get('payout')
	if payout:
		bank = seed['bank']
		store.bank_name = bank['bank_name']
		store.bank_code = bank['bank_code']
		store.account_number = bank['account_number']
		store.account_holder_name = bank['account_holder_name']
		store.paystack_subaccount_code = payout['subaccount_code']
		store.paystack_split_code = payout['split_code']
		rate = Decimal(current_commission_rate())
		offset = payout.get('stale_rate_offset')
		# Written as the rate the group was BUILT AT, which is what
		# is_split_stale() compares against. Nothing is sent to Paystack.
		store.paystack_split_commission_rate = rate if offset is None else rate + Decimal(offset)
		store.payout_verified_at = timezone.now() - timedelta(days=seed['age_days'] - 2)
	terms = seed.get('terms')
	if terms:
		store.terms_version_accepted = terms['version']
		store.terms_accepted_at = timezone.now() - timedelta(days=terms['days_ago'])
	store.save()

	StoreMembership.objects.create(
		user=owner, store=store, role=StoreMembershipRole.OWNER,
	)

	# created_at is auto_now_add, so the admin's "newest shops" ordering only
	# looks right if the backdated value is written after the insert.
	Store.objects.filter(pk=store.pk).update(
		created_at=timezone.now() - timedelta(days=seed['age_days']),
	)

	if seed.get('suspension'):
		StoreStatusEvent.objects.create(
			store=store,
			from_status=StoreStatus.ACTIVE,
			to_status=StoreStatus.SUSPENDED,
			actor=_ledger_actor(),
			note=seed['suspension']['note'],
		)
		StoreStatusEvent.objects.filter(store=store).update(
			created_at=timezone.now() - timedelta(days=seed['suspension']['after_days']),
		)

	_prepare_delivery(store, seed)
	return store


def _create_catalogue(store, seed):
	"""This shop's own categories and products, with an image on each product."""
	from products.models import Category, Product

	categories = Category.objects.bulk_create([
		Category(store=store, name=name, slug=_slug(name), is_sample=True)
		for name in seed['categories']
	])
	categories_by_name = {category.name: category for category in categories}

	products = []
	seen_slugs = set()
	flat_index = 0
	for category_name, rows in seed['categories'].items():
		category = categories_by_name[category_name]
		for name, description, price, stock, reorder_level, size in rows:
			base = _slug(name)
			slug = base
			counter = 1
			while slug in seen_slugs:
				slug = f'{base}-{counter}'
				counter += 1
			seen_slugs.add(slug)

			listed_in_catalog = None
			if flat_index == 2:
				# One product in this shop opts out of the cross-shop catalog on
				# its own, the way a vendor hides a trial line without hiding the
				# rest of the shop. NULL everywhere else means "inherit".
				listed_in_catalog = False
			elif flat_index == 5:
				listed_in_catalog = True

			product = Product(
				store=store,
				category=category,
				name=name,
				description=description,
				price=_money(price),
				stock=stock,
				reorder_level=reorder_level,
				size=size,
				slug=slug,
				is_sample=True,
				is_listed_in_catalog=listed_in_catalog,
			)
			# Assigned before the INSERT because that is when an ImageField writes
			# its file; assigning it afterwards and bulk-updating would store the
			# file object's repr in the column.
			product.image = product_image(name, store.slug, slug)
			products.append(product)
			flat_index += 1

	# bulk_create, so the product-creation notification fan-out in
	# products/signals.py does not fire: that signal writes a notification to
	# every active user, which the delete routine could not reach.
	Product.objects.bulk_create(products)
	return products


def _create_orders(store, seed, products, buyers, rng, next_number):
	"""Orders, items and payment transactions for one shop.

	Delivery is priced with ``delivery.services.calculate`` against this shop's
	own bands, the same call checkout makes, so the fee and the band recorded on
	the order are the ones the shop would really have charged.
	"""
	from delivery.services import calculate
	from orders.models import Order, OrderItem, PaymentTransaction

	if not seed['orders'] or not products or not buyers:
		return [], [], []

	buckets, bands = _destination_buckets(store, seed['destination_states'], rng)
	span = max(1, seed['age_days'] - 2)

	specs = []
	for index in range(seed['orders']):
		# The newest order is at the top of the cycle and the oldest at the
		# bottom, so Pending and Processing orders are recent and Delivered ones
		# are old. That is the shape a real book of sales is in.
		status = STATUS_CYCLE[index % len(STATUS_CYCLE)]
		progress = index / max(1, seed['orders'] - 1)
		created_at = timezone.now() - timedelta(
			days=int(span * (1 - progress)) + rng.randint(0, 4),
			hours=rng.randint(6, 21),
			minutes=rng.randint(0, 59),
		)

		buyer = buyers[rng.randrange(len(buyers))]
		location, band = _pick_destination(buckets, bands, seed['band_weights'], rng)
		if location is None:
			continue

		lines = [
			(product, rng.randint(1, 3))
			for product in rng.sample(products, min(rng.randint(1, 4), len(products)))
		]

		payment_method = 'paystack'
		if status == 'Pending':
			payment_method = rng.choice(['pay_on_delivery', 'manual', 'paystack'])
		elif rng.random() < 0.25:
			payment_method = rng.choice(['pay_on_delivery', 'manual'])

		order = Order(
			store=store,
			user=buyer,
			full_name=buyer.get_full_name() or buyer.username,
			phone=buyer.phone or f'080{rng.randint(10000000, 99999999)}',
			email=buyer.email,
			delivery_address=', '.join([
				f'{rng.randint(1, 120)} {rng.choice(STREETS)}',
				location.lga,
				location.state,
			]),
			delivery_fee=Decimal('0.00'),
			delivery_option=rng.choice(['24h', '2d']),
			delivery_state=location.state,
			delivery_lga=location.lga,
			delivery_band=band,
			total=Decimal('0.00'),
			payment_method=payment_method,
			status=status,
			notes=rng.choice([
				'', '', '', 'Please call before delivery.',
				'Leave the parcel with the security guard.',
				'Deliver after 4pm please.',
			]),
			tracking_number=(
				f'{seed["courier_prefix"]}-{rng.randint(100000, 999999)}'
				if status in ('Shipped', 'Delivered', 'Completed') else ''
			),
			shipped_at=(
				created_at + timedelta(days=1)
				if status in ('Shipped', 'Delivered', 'Completed') else None
			),
			delivered_at=(
				created_at + timedelta(days=3)
				if status in ('Delivered', 'Completed') else None
			),
			is_sample=True,
			number=next_number(),
		)
		specs.append((order, lines, created_at))

	Order.objects.bulk_create([spec[0] for spec in specs])

	# created_at is auto_now_add, and auto_now_add does not only default the
	# column: the INSERT compiler writes "now" onto the instance as well, so the
	# date this seed worked out is gone by the time the objects come back. It is
	# put back here and written by the bulk_update below.
	for order, lines, created_at in specs:
		order.created_at = created_at
		order.updated_at = created_at

	order_items = []
	for order, lines, created_at in specs:
		total = Decimal('0.00')
		for product, quantity in lines:
			order_items.append(OrderItem(
				order=order,
				product=product,
				quantity=quantity,
				price=product.price,
				is_sample=True,
			))
			total += product.price * quantity
		order.total = _money(total)

		quote = calculate(
			[Line(product) for product, _ in lines],
			state=order.delivery_state,
			lga=order.delivery_lga,
			store=store,
		)
		if quote.zone is not None:
			order.delivery_band = quote.zone
		order.delivery_fee = _money(quote.amount or 0)

	OrderItem.objects.bulk_create(order_items)
	Order.objects.bulk_update(
		[spec[0] for spec in specs],
		['total', 'delivery_fee', 'delivery_band', 'created_at', 'updated_at'],
	)

	payments = []
	for order, lines, created_at in specs:
		if order.status == 'Pending' and rng.random() < 0.5:
			continue
		if order.payment_method != 'paystack' and rng.random() < 0.6:
			continue
		payments.append(PaymentTransaction(
			reference=f'SMP-{store.pk}-{order.number}',
			store=store,
			order=order,
			amount=_money(order.total + order.delivery_fee),
			currency='NGN',
			status='failed' if order.status == 'Cancelled' else 'success',
			payment_method=order.payment_method,
			raw_response={'sample': True, 'store': store.slug},
			is_sample=True,
		))
	PaymentTransaction.objects.bulk_create(payments)

	return [spec[0] for spec in specs], order_items, payments


def _create_adjustments(store, orders, items, seed):
	"""Ledger adjustments, so the vendor payments page has something to say.

	The shop flagged ``negative_balance`` gets an adjustment larger than its own
	earned goods value, which is what pushes its outstanding balance below zero.
	That is deliberate: the platform is merchant of record for every chargeback,
	and stores/ledger.py allows the negative number rather than pretending there
	is a reserve.
	"""
	from stores.models import StoreAdjustment

	earning = [
		order for order in orders
		if order.status in ('Processing', 'Shipped', 'Delivered', 'Completed')
	]
	if not earning:
		return []

	# Only the earning orders count towards goods value, exactly as
	# stores/ledger.py computes it, and the figure is taken from the items that
	# were just written rather than recomputed from today's product prices.
	earning_ids = {order.pk for order in earning}
	goods = sum(
		(item.price * item.quantity for item in items if item.order_id in earning_ids),
		Decimal('0.00'),
	)
	if goods <= 0:
		return []

	actor = _ledger_actor()
	adjustments = [
		StoreAdjustment(
			store=store,
			order=earning[-1],
			amount=_money(goods * Decimal('0.12')),
			reason='Refund for an order the courier lost in transit.',
			external_reference='PAYSTACK-REFUND-SAMPLE-8812',
			actor=actor,
		),
	]
	if seed.get('negative_balance'):
		adjustments.append(StoreAdjustment(
			store=store,
			order=earning[0],
			amount=_money(goods * Decimal('1.35')),
			reason=(
				'Chargeback window: three card disputes settled against this shop '
				'together for more than it had earned in the period.'
			),
			external_reference='PAYSTACK-DISPUTE-SAMPLE-4471',
			actor=actor,
		))
	return StoreAdjustment.objects.bulk_create(adjustments)


def _create_activity(store, products, orders, people, rng):
	"""Activity rows with the shop attached, across all four types.

	``people`` is everyone who touched this shop without necessarily buying:
	the buyers below plus the browsers, who looked or added to a wishlist and
	never checked out. That distinction is the whole point of the vendor feed's
	two panels, and a shop awaiting approval has browsers but no buyers.

	Written directly rather than through the views that normally record them, and
	spread over the last month so the seven-day counters on both the vendor and
	the admin feed have something in them.
	"""
	from users.models_activity import Activity

	if not products or not people:
		return []

	rows = []
	for person in people:
		for _ in range(rng.randint(1, 4)):
			rows.append(Activity(
				user=person, store=store, activity_type='view',
				product=rng.choice(products),
			))
		for _ in range(rng.randint(1, 3)):
			rows.append(Activity(
				user=person, store=store,
				activity_type=rng.choice(['cart_add', 'wishlist_add']),
				product=rng.choice(products),
			))
	for order in orders:
		rows.append(Activity(
			user=order.user, store=store, activity_type='order',
			order_id=order.pk,
		))

	Activity.objects.bulk_create(rows)

	# timestamp is auto_now_add, so a history spread over a month has to be
	# written back after the insert rather than passed in.
	now = timezone.now()
	for row in rows:
		Activity.objects.filter(pk=row.pk).update(
			timestamp=now - timedelta(days=rng.randint(0, 29), hours=rng.randint(0, 23)),
		)
	return rows


def seed_sample_vendors(next_number):
	"""Seed every shop in VENDOR_SEEDS and return the counts for the summary.

	Existing sample shops are purged first, so running populate twice leaves one
	copy of the fixture rather than two. Every shop is built from a seeded random
	generator keyed on its own slug, so the second run reproduces the first.

	``next_number`` is called once per order and must return an unused order
	number. The caller owns the sequence, so the platform sample path and this one
	never hand out the same number.
	"""
	from django.contrib.auth import get_user_model

	counts = {
		'stores': 0,
		'vendor_users': 0,
		'vendor_categories': 0,
		'vendor_products': 0,
		'vendor_buyers': 0,
		'vendor_orders': 0,
		'vendor_order_items': 0,
		'vendor_payments': 0,
		'ledger_adjustments': 0,
		'activities': 0,
		'notifications': 0,
		'reviews': 0,
		'vendor_conversations': 0,
		'vendor_messages': 0,
		'feedback': 0,
		'chat_conversations': 0,
		'chat_messages': 0,
	}

	User = get_user_model()
	purge_sample_stores(delete_attached_rows=True)

	buyer_specs = {username: (first, last) for username, first, last in SHARED_BUYERS}
	buyer_ids = set()

	for seed in VENDOR_SEEDS:
		rng = random.Random(f'sample-vendor:{seed["key"]}')

		store = _create_store(seed, User)
		if store is None:
			logger.warning(
				'Skipping sample shop %s: that owner username belongs to a real account',
				seed['key'],
			)
			continue
		counts['stores'] += 1
		counts['vendor_users'] += 1

		products = _create_catalogue(store, seed)
		counts['vendor_categories'] += len(seed['categories'])
		counts['vendor_products'] += len(products)

		buyers = []
		for username in seed['buyers']:
			first, last = buyer_specs[username]
			buyer = sample_buyer(User, username, first, last)
			if buyer is not None:
				buyers.append(buyer)
				buyer_ids.add(buyer.pk)

		browsers = []
		for username in seed.get('browsers', []):
			first, last = buyer_specs[username]
			browser = sample_buyer(User, username, first, last)
			if browser is not None:
				browsers.append(browser)

		# Distinct people, not buyer-shop pairs: the same account buying from two
		# shops is one person, and counting it twice would overstate the pool.
		counts['vendor_buyers'] = len(buyer_ids | {person.pk for person in browsers})

		orders, items, payments = _create_orders(
			store, seed, products, buyers, rng, next_number,
		)
		counts['vendor_orders'] += len(orders)
		counts['vendor_order_items'] += len(items)
		counts['vendor_payments'] += len(payments)

	counts['ledger_adjustments'] += len(_create_adjustments(store, orders, items, seed))
	counts['activities'] += len(
		_create_activity(store, products, orders, buyers + browsers, rng))

	# Sample notifications for the vendor owner
	from users.models_notification import Notification
	owner = store.owner
	Notification.objects.create(
		user=owner, store=store, notification_type='order',
		title='New order received', message=f'Order {orders[0].number if orders else "N/A"} has been placed.',
		action_url=f'/vendor/orders/', is_read=False,
	)
	Notification.objects.create(
		user=owner, store=store, notification_type='product',
		title='Low stock alert', message='Some products are running low on stock.',
		action_url=f'/vendor/products/', is_read=True,
	)
	counts['notifications'] = counts.get('notifications', 0) + 2

	# Sample vendor-admin chat conversation
	from stores.models import VendorConversation, VendorMessage
	conversation = VendorConversation.objects.create(
		store=store, subject='Payout inquiry', status='open',
	)
	VendorMessage.objects.create(
		conversation=conversation, sender_type='vendor', sender=owner,
		sender_name=owner.get_full_name() or owner.username,
		message='Hello, I have a question about my payout schedule.',
	)
	VendorMessage.objects.create(
		conversation=conversation, sender_type='admin', sender=None,
		sender_name='Platform Support',
		message='Hi! Your payouts are processed automatically via Paystack. Is there a specific issue?',
	)
	counts['vendor_conversations'] = counts.get('vendor_conversations', 0) + 1
	counts['vendor_messages'] = counts.get('vendor_messages', 0) + 2

	# Sample customer feedback
	from users.models import Feedback
	buyer = rng.choice(buyers) if buyers else None
	if buyer:
		Feedback.objects.create(
			user=buyer, message='Great products and fast delivery! Very satisfied.',
			is_resolved=False,
		)
	counts['feedback'] = counts.get('feedback', 0) + (1 if buyer else 0)

	# Sample customer-vendor chat
	from core.models import ChatConversation, ChatMessage
	buyer = rng.choice(buyers) if buyers else None
	if buyer:
		conv = ChatConversation.objects.create(
			user=buyer, store=store, guest_name=buyer.get_full_name() or buyer.username,
			status='open',
		)
		ChatMessage.objects.create(
			conversation=conv, sender_type='customer',
			sender_name=buyer.get_full_name() or buyer.username,
			message='Hi, do you have this product in stock?',
		)
		ChatMessage.objects.create(
			conversation=conv, sender_type='admin',
			sender_name=store.name,
			message='Yes, we have it available. Would you like to place an order?',
		)
	counts['chat_conversations'] = counts.get('chat_conversations', 0) + (1 if buyer else 0)
	counts['chat_messages'] = counts.get('chat_messages', 0) + (2 if buyer else 0)

	# Sample product reviews from buyers
	from products.models import ProductReview
	for product in products[:3]:
		buyer = rng.choice(buyers) if buyers else None
		if buyer:
			ProductReview.objects.create(
				product=product, user=buyer, rating=rng.randint(3, 5),
				review=f'Great product, very satisfied with the quality!',
				is_approved=True,
			)
	counts['reviews'] = counts.get('reviews', 0) + min(3, len(products))

	return counts
