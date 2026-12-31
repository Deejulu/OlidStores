import uuid
from decimal import Decimal

from django.db import models, transaction, IntegrityError
from django.conf import settings
from django.core.validators import FileExtensionValidator
from stores.scopes import StoreScopedManager
from products.models import Product, ProductVariant
from django.utils import timezone

# Custom manager to exclude soft-deleted orders by default
class ActiveOrderManager(StoreScopedManager):
	"""Manager that excludes soft-deleted orders.

	Derived from StoreScopedManager rather than from Manager so that
	`Order.objects.all().for_store(store)` keeps this is_deleted filter. A
	separate scoped manager would have started from an empty queryset and
	quietly resurrected soft-deleted orders in a vendor dashboard.
	"""
	def get_queryset(self):
		return super().get_queryset().filter(is_deleted=False)

class AllOrderManager(models.Manager):
	"""Manager that includes all orders (including deleted ones)."""
	pass


class OrderNumberSequence(models.Model):
	"""Durable per-year counter so order numbers are never reused or duplicated.

	Number generation no longer scans existing orders, so soft-deleted orders
	and concurrent checkouts cannot cause a collision or an infinite retry loop.
	"""
	year = models.PositiveIntegerField(unique=True)
	last_value = models.PositiveIntegerField(default=0)

	class Meta:
		verbose_name = 'Order Number Sequence'
		verbose_name_plural = 'Order Number Sequences'

	def __str__(self):
		return f'EST-{self.year} @ {self.last_value}'

	@classmethod
	def allocate(cls, year=None):
		"""Atomically reserve and return the next order number for the given year.

		Self-healing: the counter is reconciled with the highest order number
		already present for that year, so a stale/missing counter (for example
		after a restore or a migration that ran before orders existed) can never
		reissue an existing number. Soft-deleted orders still count, so their
		numbers are never reused.
		"""
		if year is None:
			year = timezone.now().year
		import re
		prefix = f'EST-{year}-'
		pattern = re.compile(rf'^EST-{year}-(\d+)$')

		def _max_existing():
			Order = apps.get_model('orders', 'Order') if False else None
			from django.apps import apps as _apps
			Order = _apps.get_model('orders', 'Order')
			highest = 0
			for number in Order.all_objects.filter(number__startswith=prefix).values_list('number', flat=True):
				match = pattern.match(number or '')
				if match:
					highest = max(highest, int(match.group(1)))
			return highest

		for attempt in range(5):
			try:
				with transaction.atomic():
					sequence, _ = cls.objects.select_for_update().get_or_create(
						year=year,
						defaults={'last_value': 0},
					)
					sequence.last_value = max(sequence.last_value, _max_existing())
					sequence.last_value += 1
					sequence.save(update_fields=['last_value'])
					value = sequence.last_value
				return f'EST-{year}-{value:04d}'
			except IntegrityError:
				# Concurrent insert of the sequence row or a stale counter;
				# retry the allocation.
				continue
		# Final fallback: scan-based unique number.
		existing = set(Order.all_objects.filter(number__startswith=prefix).values_list('number', flat=True))
		value = _max_existing() + 1
		while f'EST-{year}-{value:04d}' in existing:
			value += 1
		return f'EST-{year}-{value:04d}'


class Cart(models.Model):
	"""
	A customer's basket.

	A cart belongs to exactly one shop: buying never crosses a shop boundary,
	so there is no multi-vendor cart, no order splitting and no shared charge.
	The store is nullable only so that carts created before the tenant layer
	landed, and carts in a context with no shop in view, keep working. Once
	bound it never changes implicitly - switching shops is an explicit choice
	made by the customer, so a stale tab can never silently lose a basket.
	"""
	user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True)
	store = models.ForeignKey('stores.Store', on_delete=models.CASCADE, null=True, blank=True, related_name='carts')
	session_key = models.CharField(max_length=40, blank=True, null=True, db_index=True)
	created_at = models.DateTimeField(auto_now_add=True)
	updated_at = models.DateTimeField(auto_now=True)

	def __str__(self):
		if self.user:
			return f"Cart for {self.user.username}"
		return f"Cart for session {self.session_key}"

	def total_items(self):
		return sum(item.quantity for item in self.items.all())

	def total_price(self):
		return sum(item.subtotal() for item in self.items.all())

	class Meta:
		indexes = [
			models.Index(fields=['user'], name='cart_user_idx'),
		]

class CartItem(models.Model):
	cart = models.ForeignKey(Cart, on_delete=models.CASCADE, related_name='items')
	product = models.ForeignKey(Product, on_delete=models.CASCADE)
	variant = models.ForeignKey(ProductVariant, on_delete=models.SET_NULL, null=True, blank=True)
	quantity = models.PositiveIntegerField(default=1)
	price = models.DecimalField(max_digits=10, decimal_places=2)
	added_at = models.DateTimeField(auto_now_add=True)

	def subtotal(self):
		return self.quantity * self.price

	def __str__(self):
		return f"{self.quantity} x {self.product.name}"

	class Meta:
		indexes = [
			models.Index(fields=['cart', 'product'], name='cartitem_cart_product_idx'),
		]

class OrderGroup(models.Model):
    """A checkout that may contain one or more per-vendor orders.

    Single-vendor checkouts continue to create exactly one Order and one
    PaymentTransaction. Multi-vendor checkouts create one OrderGroup, N Orders
    (one per vendor), and one PaymentTransaction that sits on the group rather
    than on any single shop.

    `confirmation_token` is the guest-facing credential for the group
    confirmation page. It is generated once at creation and never changes.
    """
    STATUS_CHOICES = (
        ('awaiting_payment', 'Awaiting Payment'),
        ('processing', 'Processing'),
        ('shipped', 'Shipped'),
        ('delivered', 'Delivered'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='order_groups',
    )
    confirmation_token = models.UUIDField(
        default=uuid.uuid4,
        editable=False,
        unique=True,
        db_index=True,
        help_text='Token for public order confirmation page access.',
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='awaiting_payment')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_sample = models.BooleanField(default=False, db_index=True, help_text='Marks groups created by the sample data tool')

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['confirmation_token'], name='ordergroup_token'),
            models.Index(fields=['user', '-created_at'], name='ordergroup_user_created'),
            models.Index(fields=['status'], name='ordergroup_status'),
        ]

    def __str__(self):
        return f'OrderGroup #{self.id} - {self.user} - {self.status}'


class Order(models.Model):
	# The shop this order was placed in. PROTECT, not CASCADE: an order is a
	# financial record and must never disappear because a store was removed.
	store = models.ForeignKey('stores.Store', on_delete=models.PROTECT, related_name='orders')
	STATUS_CHOICES = (
		('Pending', 'Pending'),
		('Processing', 'Processing'),
		('Shipped', 'Shipped'),
		('Delivered', 'Delivered'),
		('Completed', 'Completed'),
		('Cancelled', 'Cancelled'),
	)

	user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
	full_name = models.CharField(max_length=100)
	phone = models.CharField(max_length=20)
	email = models.EmailField(blank=True)
	delivery_address = models.TextField()
	delivery_fee = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
	delivery_option = models.CharField(max_length=10, choices=(('24h', 'Standard'), ('2d', 'Extended')), default='2d')
	delivery_zone = models.ForeignKey('delivery.DeliveryZone', null=True, blank=True, on_delete=models.SET_NULL, related_name='orders')
	# Which band this order priced under. Delivery is per shop now, so a new
	# order records the shop's own band. delivery_zone above is retained only
	# to keep historical orders readable, and is not written for new orders.
	delivery_band = models.ForeignKey('delivery.StoreDeliveryBand', null=True, blank=True, on_delete=models.SET_NULL, related_name='orders')
	delivery_state = models.CharField(max_length=80, blank=True, default='', help_text='State chosen at checkout (pricing zone)')
	delivery_lga = models.CharField(max_length=120, blank=True, default='', help_text='LGA chosen at checkout (pricing zone)')
	delivery_city = models.CharField(max_length=120, blank=True, default='', help_text='Major city chosen at checkout (pricing zone)')
	# Location Picker snapshot. delivery_lga is RESOLVED server-side from the
	# town the customer picked, and is stored as a name rather than a foreign
	# key on purpose: the curated lists are editable, and a later edit must
	# never rewrite what a past order said it was delivering to.
	delivery_town = models.CharField(max_length=120, blank=True, default='', help_text='Town chosen at checkout, as it was when the order was placed')
	# Where the LGA actually came from, so an old order can still be read
	# after the picker changes shape: 'town', 'city', 'lga' or 'fallback'.
	delivery_lga_source = models.CharField(max_length=10, blank=True, default='')
	total = models.DecimalField(max_digits=10, decimal_places=2)
	# The commission rate actually applied when this order was placed, as a
	# percentage (10.00 = 10%).
	#
	# It is captured rather than read live because the rate is a moving setting.
	# Without it, changing the rate in admin silently rewrote the commission on
	# every historical sale, and a refund would then reverse on a ratio that was
	# never charged. Nullable so orders placed before this field existed keep
	# working; those fall back to the live rate, which is a known gap rather
	# than a silent one - see stores.ledger.effective_rate_for_order.
	commission_rate_snapshot = models.DecimalField(
		max_digits=5,
		decimal_places=2,
		null=True,
		blank=True,
		help_text='Commission percentage applied at the time this order was placed.',
	)
	payment_method = models.CharField(max_length=50, blank=True, null=True, help_text='Selected payment method for this order (paystack, manual, pay_on_delivery)')
	status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='Pending')
	notes = models.TextField(blank=True, default='')
	receipt = models.FileField(
		upload_to='receipts/', 
		blank=True, 
		null=True, 
		validators=[FileExtensionValidator(allowed_extensions=['pdf', 'jpg', 'jpeg', 'png'])],
		help_text='Upload payment receipt (PDF or image only, max 5MB)'
	)
	created_at = models.DateTimeField(auto_now_add=True)
	updated_at = models.DateTimeField(auto_now=True)

	# Timestamps for fulfillment — set when status transitions occur
	shipped_at = models.DateTimeField(null=True, blank=True, help_text='When the order was marked shipped')
	delivered_at = models.DateTimeField(null=True, blank=True, help_text='When the order was marked delivered')

	tracking_number = models.CharField(max_length=100, blank=True, null=True, db_index=True, help_text='Carrier tracking number for this order')
	number = models.CharField(max_length=30, unique=True, blank=True, help_text='Human-friendly order number (e.g. EST-2026-0001)')

	# Soft delete fields
	is_deleted = models.BooleanField(default=False, db_index=True)
	deleted_at = models.DateTimeField(null=True, blank=True)

	confirmation_token = models.UUIDField(default=uuid.uuid4, editable=False, db_index=True, help_text='Token for public order confirmation page access')

	# Sample data flag
	is_sample = models.BooleanField(default=False, db_index=True, help_text='Marks orders created by the sample data tool')

	# Custom managers
	objects = ActiveOrderManager()  # Default manager (excludes deleted)
	all_objects = AllOrderManager()  # Includes deleted orders

	# The checkout group this order belongs to. Nullable so existing single-vendor
	# orders and out-of-band creations keep working; new checkouts set it when a
	# group is built. A group is the unit of guest confirmation access when the
	# basket spans vendors; individual orders still carry their own confirmation
	# token for direct links.
	order_group = models.ForeignKey('orders.OrderGroup', on_delete=models.SET_NULL, null=True, blank=True, related_name='orders')

	class Meta:
		ordering = ['-created_at']
		indexes = [
			models.Index(fields=['user', '-created_at'], name='order_user_created'),
			models.Index(fields=['status'], name='order_status'),
			models.Index(fields=['-created_at'], name='order_created_desc'),
			models.Index(fields=['status', '-created_at'], name='order_status_created'),
			models.Index(fields=['is_deleted', '-created_at'], name='order_deleted_created'),
		]

	def __str__(self):
		return f"Order #{self.number or self.id} - {self.full_name}"

	def _generate_order_number(self):
		return OrderNumberSequence.allocate()

	def save(self, *args, **kwargs):
		if not self.number:
			self.number = self._generate_order_number()
		super().save(*args, **kwargs)
	
	def grand_total(self):
		"""Calculate grand total (subtotal + delivery fee)"""
		from decimal import Decimal
		total = self.total if isinstance(self.total, Decimal) else Decimal(str(self.total))
		delivery_fee = self.delivery_fee if isinstance(self.delivery_fee, Decimal) else Decimal(str(self.delivery_fee))
		return total + delivery_fee

	def soft_delete(self):
		"""Mark order as deleted without removing from database and reverse stock."""
		from .utils import reverse_order_stock
		
		# Reverse stock before marking as deleted
		reverse_order_stock(self)
		
		# Mark as deleted
		self.is_deleted = True
		self.deleted_at = timezone.now()
		self.save(update_fields=['is_deleted', 'deleted_at', 'updated_at'])

class OrderItem(models.Model):
	order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='items')
	product = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True)
	variant = models.ForeignKey(ProductVariant, on_delete=models.SET_NULL, null=True, blank=True)
	quantity = models.PositiveIntegerField(default=1)
	price = models.DecimalField(max_digits=10, decimal_places=2)
	is_sample = models.BooleanField(default=False, help_text='Marks order items created by the sample data tool')

	def subtotal(self):
		return self.quantity * self.price

	def __str__(self):
		return f"{self.quantity} x {self.product.name}"

class PaymentTransaction(models.Model):
	"""Record external payment transactions (Paystack) for audit and idempotency.

	`store` is denormalised rather than derived from the order because a webhook
	can arrive for a reference that was never linked to an order — the handler
	deliberately refuses to guess — and such a transaction still has to be
	attributed somewhere for manual reconciliation. When an order IS linked the
	two must agree, so save() reconciles them in one place rather than leaving
	agreement to convention on every call site.
	"""
	reference = models.CharField(max_length=255, unique=True)
	store = models.ForeignKey('stores.Store', on_delete=models.PROTECT, related_name='payment_transactions', null=True, blank=True)
	order = models.ForeignKey(Order, on_delete=models.SET_NULL, null=True, blank=True)
	# The checkout group this transaction belongs to. Set for multi-vendor
	# checkouts where one charge covers N orders; left blank for single-vendor.
	order_group = models.ForeignKey('orders.OrderGroup', on_delete=models.SET_NULL, null=True, blank=True, related_name='payment_transactions')
	amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
	currency = models.CharField(max_length=10, default='NGN')
	status = models.CharField(max_length=50, blank=True)
	payment_method = models.CharField(max_length=50, blank=True, null=True, help_text='Payment channel: card, bank, ussd, qr, etc.')
	raw_response = models.JSONField(null=True, blank=True)
	# The split group this charge was made under, recorded so a payment can be
	# traced to the subaccount it settled through. Empty when payouts are off.
	#
	# IMPORTANT: this is the PER-STORE cached split group only. Dynamic checkout
	# split groups must never be written here, or stores/payouts.py's per-store
	# cache will believe a reusable group exists and skew the single-vendor path.
	split_code = models.CharField(max_length=64, blank=True, default='')
	created_at = models.DateTimeField(auto_now_add=True)
	is_sample = models.BooleanField(default=False, help_text='Marks payment transactions created by the sample data tool')
	settled_to_vendor = models.BooleanField(default=False, help_text='Whether the vendor share has been paid to the vendor bank account')
	settled_to_vendor = models.BooleanField(default=False, help_text='Whether the vendor share has been paid to the vendor bank account')

	def __str__(self):
		return f"Paystack {self.reference} ({self.status})"

	def save(self, *args, **kwargs):
		# For single-vendor orders the linked order is the authority on store.
		# For multi-vendor orders the linked order_group may have no single store,
		# so we only reconcile when there is exactly one order attached.
		if self.order_id and self.store_id:
			order_store_id = Order.objects.filter(pk=self.order_id).values_list('store_id', flat=True).first()
			if order_store_id and order_store_id != self.store_id:
				self.store_id = order_store_id
		super().save(*args, **kwargs)

class WebhookEvent(models.Model):
	"""Store raw webhook events for reliable processing and retries."""
	provider = models.CharField(max_length=50, default='paystack')
	event_type = models.CharField(max_length=100)
	reference = models.CharField(max_length=255, blank=True, null=True)
	payload = models.JSONField()
	headers = models.JSONField(null=True, blank=True)
	processed = models.BooleanField(default=False)
	attempts = models.IntegerField(default=0)
	last_attempt = models.DateTimeField(null=True, blank=True)
	response_text = models.TextField(blank=True)
	created_at = models.DateTimeField(auto_now_add=True)
	processed_at = models.DateTimeField(null=True, blank=True)

	class Meta:
		ordering = ['-created_at']

	def __str__(self):
		return f"Webhook {self.provider}:{self.event_type} ref={self.reference} processed={self.processed}"

class OrderAuditLog(models.Model):
	"""Audit log for tracking order changes, including stock reversals."""
	ACTION_CHOICES = (
		('cancel', 'Cancelled'),
		('delete', 'Deleted'),
		('status_change', 'Status Changed'),
		('stock_reversal', 'Stock Reversal'),
		('update', 'Updated'),
	)
	
	order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='audit_logs')
	action = models.CharField(max_length=20, choices=ACTION_CHOICES)
	changes = models.JSONField(default=dict, blank=True, help_text='Dict of field changes with [old_value, new_value]')
	stock_reversed = models.JSONField(default=dict, blank=True, help_text='Stock reversals: {product_id: qty, variant_id: qty}')
	created_at = models.DateTimeField(auto_now_add=True)

	class Meta:
		ordering = ['-created_at']
		indexes = [
			models.Index(fields=['order', '-created_at'], name='orderaudit_order_created'),
		]

	def __str__(self):
		return f"Order {self.order.id} - {self.action} at {self.created_at}"

class CheckoutSettings(models.Model):
    delivery_fee_24h = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name='Standard Delivery Fee', help_text="Delivery fee for standard delivery")
    delivery_fee_2d = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name='Extended Delivery Fee', help_text="Delivery fee for extended delivery")
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return "Checkout Settings"

    class Meta:
        verbose_name = "Checkout Setting"
        verbose_name_plural = "Checkout Settings"

class PaymentSettings(models.Model):
    enable_paystack = models.BooleanField(default=True, help_text='Allow Paystack checkout when the public key is configured.')
    enable_manual_transfer = models.BooleanField(default=True, help_text='Allow manual bank transfer checkout.')
    enable_pay_on_delivery = models.BooleanField(default=False, help_text='Allow pay-on-delivery checkout option.')
    pay_on_delivery_max = models.DecimalField(max_digits=12, decimal_places=2, default=100000.00, help_text='Maximum order total eligible for pay on delivery.')
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return "Payment Settings"

    class Meta:
        verbose_name = "Payment Setting"
        verbose_name_plural = "Payment Settings"

