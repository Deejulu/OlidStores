from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator
from django.utils.text import slugify

from .storage import private_document_storage


class StoreStatus(models.TextChoices):
	DRAFT = 'draft', 'Draft'
	SUBMITTED = 'submitted', 'Submitted'
	APPROVED = 'approved', 'Approved'
	PAYOUT_SETUP_PENDING = 'payout_setup_pending', 'Payout setup pending'
	ACTIVE = 'active', 'Active'
	VERIFICATION_FAILED = 'verification_failed', 'Verification failed'
	SUSPENDED = 'suspended', 'Suspended'


PUBLICLY_LISTABLE_STATUSES = {StoreStatus.ACTIVE}


class Store(models.Model):
	"""One vendor's own shop.

	A store is a tenant boundary. Every product, category, order and payment
	carries a store foreign key, and every customer-facing shop page is scoped
	by the store resolved from the URL. This app must not import products or
	orders: every other app depends on it.
	"""

	name = models.CharField(max_length=120)
	slug = models.SlugField(max_length=120, unique=True)
	owner = models.ForeignKey(
		settings.AUTH_USER_MODEL,
		on_delete=models.PROTECT,
		related_name='owned_stores',
		help_text='The vendor principal. NOT an authorisation source: vendor '
			'permissions come from StoreMembership only, which is what lets a '
			'person sell on one store and buy from another.',
	)
	status = models.CharField(
		max_length=32,
		choices=StoreStatus.choices,
		default=StoreStatus.DRAFT,
		db_index=True,
	)
	tagline = models.CharField(
		max_length=200,
		blank=True,
		default='',
		help_text='Shown in the /shops/ directory. What this shop sells.',
	)
	description = models.TextField(blank=True, default='')
	is_listed_in_directory = models.BooleanField(
		default=False,
		db_index=True,
		help_text='Opt in to appearing on the public /shops/ directory.',
	)
	# Independent of the directory toggle: a vendor can hide from /shops/ and
	# still be reachable through /catalog/, or the reverse. Both are opt in.
	is_listed_in_catalog = models.BooleanField(
		default=False,
		db_index=True,
		help_text='Opt in to having this shop\'s products appear in the '
			'platform catalog at /catalog/.',
	)

	# Vendor-facing brand and contact details. Publishing is opt in per field:
	# the brand name shows on products by default, the rest do not.
	logo = models.ImageField(upload_to='stores/logos/', blank=True, null=True)
	banner = models.ImageField(upload_to='stores/banners/', blank=True, null=True)
	contact_email = models.EmailField(blank=True, default='')
	contact_phone = models.CharField(max_length=20, blank=True, default='')
	social_links = models.JSONField(
		blank=True,
		default=dict,
		help_text='Mapping of network name to URL, e.g. {"instagram": "..."}.',
	)
	show_contact_email = models.BooleanField(default=False)
	show_contact_phone = models.BooleanField(default=False)
	show_social_links = models.BooleanField(default=False)
	return_policy = models.TextField(blank=True, default='')
	about = models.TextField(blank=True, default='')

	# Shop theming. A vendor picks a single accent colour for their storefront;
	# everything else stays on the platform's neutral palette so shops read as
	# one family rather than a clash of six different brands. Empty means
	# "use the default" - a partial colour never reaches the template.
	theme_color = models.CharField(
		max_length=20, blank=True, default='',
		help_text='Accent colour for this shop\'s storefront, e.g. #2563eb or #16a34a. '
		          'Leave blank to use the platform default.',
	)
	# Storefront layout variant chosen by the vendor.
	LAYOUT_CHOICES = (
		('classic', 'Classic'),
		('modern', 'Modern'),
		('minimal', 'Minimal'),
	)
	FONT_FAMILY_CHOICES = (
		('inherit', 'Platform default'),
		('Inter', 'Inter'),
		('Poppins', 'Poppins'),
		('Playfair Display', 'Playfair Display'),
		('Montserrat', 'Montserrat'),
		('Lora', 'Lora'),
	)
	FONT_STYLE_CHOICES = (
		('normal', 'Normal'),
		('italic', 'Italic'),
		('bold', 'Bold'),
	)
	layout = models.CharField(
		max_length=20, choices=LAYOUT_CHOICES, default='classic', blank=True,
		help_text='Overall storefront layout structure.',
	)
	shop_font_family = models.CharField(
		max_length=40, choices=FONT_FAMILY_CHOICES, default='inherit', blank=True,
		help_text='Font family for the shop name and headings.',
	)
	shop_font_style = models.CharField(
		max_length=20, choices=FONT_STYLE_CHOICES, default='normal', blank=True,
		help_text='Font style for the shop name.',
	)

	# Payout details. Collected at signup, verified by Paystack subaccount
	# creation, which is what moves the store to ACTIVE.
	bank_name = models.CharField(max_length=100, blank=True, default='')
	bank_code = models.CharField(max_length=10, blank=True, default='')
	account_number = models.CharField(max_length=20, blank=True, default='')
	account_holder_name = models.CharField(max_length=120, blank=True, default='')
	# Identity documents backing those bank details. Private storage, never
	# public media: Product.image and Order.receipt are ordinary FileFields and
	# this must not follow that pattern.
	kyc_document = models.FileField(
		upload_to='stores/kyc/%Y/%m/', blank=True, null=True,
		storage=private_document_storage,
	)
	kyc_document_name = models.CharField(max_length=200, blank=True, default='')
	paystack_subaccount_code = models.CharField(max_length=64, blank=True, default='')
	paystack_split_code = models.CharField(max_length=64, blank=True, default='')
	# The commission rate the split group was BUILT AT. A mismatch with the
	# current rate means the group would pay the vendor the old share, which is
	# a silent under-payment, so it is recorded and checked rather than assumed.
	paystack_split_commission_rate = models.DecimalField(
		max_digits=5, decimal_places=2, null=True, blank=True,
	)
	# This vendor's own commission override. NULL inherits the platform rate,
	# so most vendors stay on the single global rate and only the ones an
	# operator chose explicitly differ.
	commission_override = models.DecimalField(
		max_digits=5, decimal_places=2, null=True, blank=True,
		validators=[MinValueValidator(0), MaxValueValidator(100)],
		help_text='Leave blank to use the platform commission rate. Otherwise the '
		          'platform takes this percentage of goods value instead.',
	)
	payout_verified_at = models.DateTimeField(null=True, blank=True)
	payout_verification_error = models.TextField(blank=True, default='')
	terms_version_accepted = models.CharField(max_length=20, blank=True, default='')
	terms_accepted_at = models.DateTimeField(null=True, blank=True)
	onboarding_tour_completed = models.BooleanField(
		default=False,
		help_text='Whether the vendor has completed the compulsory shop setup tour.',
	)

	created_at = models.DateTimeField(auto_now_add=True)
	updated_at = models.DateTimeField(auto_now=True)

	class Meta:
		ordering = ['name']
		indexes = [
			models.Index(fields=['status', 'is_listed_in_directory'], name='store_listing_idx'),
		]

	def __str__(self):
		return f'{self.name} ({self.slug})'

	RESERVED_SLUGS = {
		'admin', 'shop', 'shops', 'cart', 'checkout', 'accounts', 'admin-dashboard',
		'platform', 'vendor', 'stores', 'search', 'delivery', 'products', 'about',
		'contact', 'gallery', 'faq', 'help', 'privacy-policy', 'terms-conditions',
		'shipping', 'returns', 'api', 'static', 'media', 'login', 'logout', 'signup',
	}

	def save(self, *args, **kwargs):
		if not self.slug:
			base = slugify(self.name) or 'store'
			if base in self.RESERVED_SLUGS:
				base = f'{base}-shop'
			slug = base
			counter = 1
			qs = Store.objects.exclude(pk=self.pk) if self.pk else Store.objects.all()
			while qs.filter(slug=slug).exists():
				slug = f'{base}-{counter}'
				counter += 1
			self.slug = slug
		super().save(*args, **kwargs)

	@property
	def is_active(self):
		return self.status == StoreStatus.ACTIVE

	@property
	def active_delivery_state_names(self):
		return list(self.delivery_states.filter(is_active=True).values_list('name', flat=True))

	@property
	def covered_towns_count(self):
		return self.town_delivery.filter(is_active=True).count()

	@property
	def is_publicly_visible(self):
		"""Whether this store may appear on public surfaces at all.

		The directory query should use the same predicate as a filter so the
		rule lives in exactly one place.
		"""
		return self.status in PUBLICLY_LISTABLE_STATUSES and self.is_listed_in_directory


class PlatformSetting(models.Model):
	"""Platform-wide money configuration. Deliberately a single sparse row.

	There is exactly one commission rate for the whole platform and no
	per-vendor override in v1. It is cached because it is read on every checkout
	quote; save() invalidates the cache so no setter can forget.
	"""

	commission_rate = models.DecimalField(
		max_digits=5,
		decimal_places=2,
		default=Decimal('0.00'),
		help_text='The platform\'s single commission percentage, applied to every '
			'vendor. Settles to the platform\'s main account; vendor settlement is '
			'always on goods value, never on delivery fees.',
	)

	updated_at = models.DateTimeField(auto_now=True)

	class Meta:
		verbose_name = 'Platform Setting'
		verbose_name_plural = 'Platform Settings'

	def __str__(self):
		return f'Commission {self.commission_rate}%'

	def save(self, *args, **kwargs):
		from django.core.cache import cache
		super().save(*args, **kwargs)
		cache.delete('platform_commission_rate')


class StoreStatusEvent(models.Model):
	"""Audit trail for activation state changes.

	"Who suspended this shop and why" is otherwise unanswerable after the fact,
	which matters because suspension is reversible and a vendor has to be able
	to see the reason. Deliberately not derived from the order audit log, which
	is order-scoped.
	"""

	store = models.ForeignKey(
		Store,
		on_delete=models.CASCADE,
		related_name='status_events',
	)
	from_status = models.CharField(max_length=32, blank=True, default='')
	to_status = models.CharField(max_length=32, choices=StoreStatus.choices)
	actor = models.ForeignKey(
		settings.AUTH_USER_MODEL,
		on_delete=models.SET_NULL,
		null=True,
		blank=True,
		related_name='store_status_events',
	)
	note = models.TextField(blank=True, default='')
	created_at = models.DateTimeField(auto_now_add=True)

	class Meta:
		ordering = ['-created_at']
		indexes = [
			models.Index(fields=['store', '-created_at'], name='store_event_created'),
		]

	def __str__(self):
		return f'{self.store}: {self.from_status or "new"} -> {self.to_status}'


class StoreMembershipRole(models.TextChoices):
	OWNER = 'owner', 'Owner'
	MANAGER = 'manager', 'Manager'
	STAFF = 'staff', 'Staff'


class StoreMembership(models.Model):
	"""A user's relationship to a store.

	This is the ONLY source of vendor authorisation. There is deliberately no
	'business_owner' role on the user model: a person may sell on one store and
	buy from another, and role stays for platform concerns.
	"""

	user = models.ForeignKey(
		settings.AUTH_USER_MODEL,
		on_delete=models.CASCADE,
		related_name='store_memberships',
	)
	store = models.ForeignKey(
		Store,
		on_delete=models.CASCADE,
		related_name='memberships',
	)
	role = models.CharField(
		max_length=20,
		choices=StoreMembershipRole.choices,
		default=StoreMembershipRole.OWNER,
	)
	created_at = models.DateTimeField(auto_now_add=True)

	class Meta:
		# store_id, not store: ordering by a foreign key NAME in Django resolves
		# to the RELATED model's default ordering, and Store orders by name. That
		# would pick a vendor's shop alphabetically rather than the one they
		# actually set up.
		ordering = ['store_id', 'id']
		constraints = [
			models.UniqueConstraint(fields=['user', 'store'], name='unique_store_membership'),
		]
		indexes = [
			models.Index(fields=['user'], name='membership_user_idx'),
			models.Index(fields=['store'], name='membership_store_idx'),
		]

	def __str__(self):
		return f'{self.user} @ {self.store} ({self.role})'

	def can(self, permission):
		"""Whether this membership grants a permission on the store.

		Only the owner role exists in v1, but the switch is written against the
		role set so manager and staff can be added without touching call sites.
		"""
		if self.role == StoreMembershipRole.OWNER:
			return True
		return False


class AppendOnlyQuerySet(models.QuerySet):
	def update(self, **kwargs):
		raise TypeError('Append-only records cannot be updated.')

	def delete(self):
		raise TypeError('Append-only records cannot be deleted.')

	def bulk_update(self, objs, fields, batch_size=None):
		raise TypeError('Append-only records cannot be updated.')


class StoreAdjustment(models.Model):
	"""An immutable ledger adjustment; it does not itself issue a refund."""

	store = models.ForeignKey(
		Store, on_delete=models.PROTECT, related_name='ledger_adjustments',
	)
	order = models.ForeignKey(
		'orders.Order', on_delete=models.PROTECT, related_name='store_adjustments',
	)
	amount = models.DecimalField(
		max_digits=10,
		decimal_places=2,
		validators=[MinValueValidator(Decimal('0.01'))],
		help_text='Positive amount deducted from the vendor entitlement.',
	)
	reason = models.TextField()
	external_reference = models.CharField(max_length=120, blank=True, default='')
	actor = models.ForeignKey(
		settings.AUTH_USER_MODEL,
		on_delete=models.PROTECT,
		related_name='recorded_store_adjustments',
	)
	created_at = models.DateTimeField(auto_now_add=True)

	objects = AppendOnlyQuerySet.as_manager()

	class Meta:
		ordering = ['-created_at', '-pk']
		indexes = [
			models.Index(fields=['store', '-created_at'], name='adjust_store_created'),
			models.Index(fields=['order', '-created_at'], name='adjust_order_created'),
		]
		constraints = [
			models.CheckConstraint(
				condition=models.Q(amount__gt=0),
				name='storeadj_amount_positive',
			),
		]

	def clean(self):
		super().clean()
		if self.store_id and self.order_id and self.store_id != self.order.store_id:
			raise ValidationError({'order': 'The order must belong to this shop.'})
		if not self.reason.strip():
			raise ValidationError({'reason': 'A reason is required.'})

	def save(self, *args, **kwargs):
		if self.pk and type(self).objects.filter(pk=self.pk).exists():
			raise ValidationError('Ledger adjustments are append-only.')
		self.full_clean()
		return super().save(*args, **kwargs)

	def delete(self, *args, **kwargs):
		raise ValidationError('Ledger adjustments are append-only.')

	def __str__(self):
		return f'{self.store} adjustment {self.amount} for {self.order}'


class VendorConversation(models.Model):
	"""A private support thread between one shop and platform administration."""

	STATUS_OPEN = 'open'
	STATUS_CLOSED = 'closed'
	STATUS_CHOICES = [
		(STATUS_OPEN, 'Open'),
		(STATUS_CLOSED, 'Closed'),
	]

	store = models.ForeignKey(
		Store, on_delete=models.PROTECT, related_name='vendor_conversations',
	)
	subject = models.CharField(max_length=200)
	status = models.CharField(
		max_length=20, choices=STATUS_CHOICES, default=STATUS_OPEN,
		db_index=True,
	)
	created_at = models.DateTimeField(auto_now_add=True)
	updated_at = models.DateTimeField(auto_now=True)

	class Meta:
		ordering = ['-updated_at', '-pk']
		indexes = [
			models.Index(
				fields=['store', 'status', '-updated_at'],
				name='vchat_store_status_upd',
			),
		]

	def __str__(self):
		return f'{self.store}: {self.subject}'


class VendorMessage(models.Model):
	SENDER_VENDOR = 'vendor'
	SENDER_ADMIN = 'admin'
	SENDER_CHOICES = [
		(SENDER_VENDOR, 'Vendor'),
		(SENDER_ADMIN, 'Platform admin'),
	]

	conversation = models.ForeignKey(
		VendorConversation,
		on_delete=models.PROTECT,
		related_name='messages',
	)
	sender_type = models.CharField(max_length=20, choices=SENDER_CHOICES)
	sender = models.ForeignKey(
		settings.AUTH_USER_MODEL,
		on_delete=models.SET_NULL,
		null=True,
		blank=True,
		related_name='vendor_messages',
	)
	sender_name = models.CharField(max_length=200)
	message = models.TextField()
	created_at = models.DateTimeField(auto_now_add=True)

	objects = AppendOnlyQuerySet.as_manager()

	class Meta:
		ordering = ['created_at', 'pk']
		indexes = [
			models.Index(
				fields=['conversation', 'created_at'],
				name='vmsg_conv_created',
			),
		]

	def save(self, *args, **kwargs):
		if self.pk and type(self).objects.filter(pk=self.pk).exists():
			raise ValidationError('Messages are append-only.')
		self.full_clean()
		return super().save(*args, **kwargs)

	def delete(self, *args, **kwargs):
		raise ValidationError('Messages are append-only.')

	def __str__(self):
		return f'[{self.sender_type}] {self.message[:60]}'


class Refund(models.Model):
	"""Money returned to a customer, and the split it reverses.

	A refund is the only thing that takes earned money back off a vendor's
	balance, so it carries the whole reversal with it rather than being recomputed
	later. The columns that matter are the split ones:

	  * ``commission_rate`` is captured when the refund is issued. The rule is
	    that a refund reverses on the ratio that was actually charged on THAT
	    sale, so changing the platform rate afterwards must not quietly rewrite
	    what a past refund cost.
	  * ``goods_amount`` is separated from ``amount`` because commission is
	    charged on goods and never on delivery. Returning a customer's delivery
	    fee costs the platform that fee and nothing else, so the vendor's share
	    has to be worked out on the goods portion only.
	  * ``vendor_share`` is what comes back out of what the vendor is owed.

	Append-only, like the audit rows it sits beside: a refund that can be edited
	after the fact is a refund nobody can trust.
	"""

	order = models.ForeignKey(
		'orders.Order',
		on_delete=models.CASCADE,
		related_name='refunds',
	)
	store = models.ForeignKey(
		'stores.Store',
		on_delete=models.PROTECT,
		related_name='refunds',
		help_text='Denormalised from the order so a ledger read never has to join.',
	)

	#: Total returned to the customer, delivery included.
	amount = models.DecimalField(max_digits=12, decimal_places=2)
	#: The part of it that was goods. Commission is charged on this and never on
	#: delivery, so the two are tracked apart.
	goods_amount = models.DecimalField(max_digits=12, decimal_places=2)
	#: The platform commission percentage that applied when this was issued.
	commission_rate = models.DecimalField(
		max_digits=6, decimal_places=2,
		help_text='Captured at issue time, not read live, so a later rate change '
		          'cannot rewrite this refund.',
	)
	#: What comes back out of the vendor's owed balance.
	vendor_share = models.DecimalField(max_digits=12, decimal_places=2)
	#: Commission the platform gives back with the refund.
	platform_commission = models.DecimalField(max_digits=12, decimal_places=2)

	reason = models.TextField(blank=True, default='')
	reference = models.CharField(
		max_length=120, blank=True, default='',
		help_text='Paystack refund id, or a note for a refund paid by hand.',
	)
	created_by = models.ForeignKey(
		settings.AUTH_USER_MODEL,
		on_delete=models.SET_NULL, null=True, blank=True,
		related_name='refunds_issued',
	)
	created_at = models.DateTimeField(auto_now_add=True)

	class Meta:
		ordering = ['-created_at', '-pk']
		indexes = [
			models.Index(fields=['store', 'created_at'], name='refund_store_created'),
			models.Index(fields=['order'], name='refund_order_idx'),
		]

	def save(self, *args, **kwargs):
		if self.pk and type(self).objects.filter(pk=self.pk).exists():
			raise ValidationError('Refunds are append-only.')
		# The shop comes off the order, always. A refund attributed to a shop
		# other than the one that took the money is the one mistake here that
		# silently misreports a balance, so it cannot be expressed at all.
		if self.order_id and not self.store_id:
			self.store_id = self.order.store_id
		if self.order_id and self.store_id and self.order.store_id != self.store_id:
			raise ValidationError(
				'A refund belongs to the shop that took the order.'
			)
		self.full_clean()
		return super().save(*args, **kwargs)

	def delete(self, *args, **kwargs):
		raise ValidationError('Refunds are append-only.')

	def __str__(self):
		return f'{self.store.name} refund {self.amount} on {self.order_id}'


class Payout(models.Model):
	"""A real transfer of money to a vendor.

	Nothing here moves money by itself: it is a record of a transfer that
	happened in Paystack, or a manual payment recorded for reconciliation.
	The outstanding balance is earned minus paid, so a vendor cannot be paid
	twice for the same sale without a corresponding earning row.
	"""
	store = models.ForeignKey(
		Store, on_delete=models.PROTECT, related_name='payouts',
	)
	amount = models.DecimalField(
		max_digits=12, decimal_places=2,
		validators=[MinValueValidator(Decimal('0.01'))],
	)
	paid_at = models.DateTimeField(
		help_text='When the transfer actually landed, or when it was recorded.',
	)
	note = models.TextField(
		blank=True, default='',
		help_text='Paystack transfer id, or a note for a manual payout.',
	)
	recorded_by = models.ForeignKey(
		settings.AUTH_USER_MODEL,
		on_delete=models.SET_NULL, null=True, blank=True,
		related_name='payouts_recorded',
	)
	created_at = models.DateTimeField(auto_now_add=True)

	class Meta:
		ordering = ['-paid_at', '-pk']
		indexes = [
			models.Index(fields=['store', 'paid_at'], name='payout_store_paid_at'),
		]

	def __str__(self):
		return f'{self.store.name} payout {self.amount} at {self.paid_at:%Y-%m-%d}'


class ShopShowcase(models.Model):
    """Vendor-curated showcase products for a shop's home page slider."""

    store = models.ForeignKey('stores.Store', on_delete=models.CASCADE, related_name='showcase_items')
    product = models.ForeignKey('products.Product', on_delete=models.CASCADE, related_name='showcase_entries')
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['position', 'id']
        constraints = [
            models.UniqueConstraint(fields=['store', 'product'], name='unique_showcase_product_per_store'),
        ]
        indexes = [
            models.Index(fields=['store', 'position'], name='showcase_store_position'),
        ]

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.product.store_id != self.store_id:
            raise ValidationError('Product does not belong to this shop.')
        if not self.pk and self.store.showcase_items.count() >= 10:
            raise ValidationError('A shop may showcase at most 10 products.')

    def save(self, *args, **kwargs):
        from django.core.exceptions import ValidationError
        if self.product.store_id != self.store_id:
            raise ValidationError('Product does not belong to this shop.')
        if not self.pk and self.store.showcase_items.count() >= 10:
            raise ValidationError('A shop may showcase at most 10 products.')
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.store.name}: {self.product.name} @ {self.position}'
