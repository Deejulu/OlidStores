"""
Formula-based delivery pricing.

The store owner sets ONE number - the base price for a Small item delivered
inside Zone 1 (their own area, Ekpan/Warri). Every other price is derived:

    delivery_price = base_price x zone.multiplier x size_rule.multiplier

Both the zone multipliers and the size multipliers live in the database so they
can be changed from the admin without touching code or touching each location
individually.
"""
from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from products.models import Product
from stores.utils import get_default_store


class DeliveryZone(models.Model):
    """A band of distance from the store, with its own price multiplier.

    Zone 1 is the base area: its multiplier is 1.0, meaning customers there pay
    the base price for a Small item.
    """

    code = models.SlugField(max_length=20, unique=True)
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=200, blank=True)
    multiplier = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal('1.00'),
        validators=[MinValueValidator(Decimal('0.01'))],
        help_text='Zone 1 should stay at 1.00 - that is the base price.',
    )
    max_km = models.DecimalField(
        max_digits=8,
        decimal_places=1,
        null=True,
        blank=True,
        help_text='Upper edge of this distance band, in km from the base location. '
                  'Leave blank for the final open-ended band. Reassigning zones '
                  'places each location in the first band that covers its distance.',
    )
    is_available = models.BooleanField(
        default=True,
        help_text='Uncheck to stop checkout accepting this zone. The zone and its '
                  'multiplier stay in the system so it can be switched back on later.',
    )
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['sort_order', 'id']
        verbose_name = 'Delivery Zone'
        verbose_name_plural = 'Delivery Zones'

    def __str__(self):
        return self.name

    def price_for(self, base_price, size_multiplier):
        """Delivery price for a given base price and size multiplier."""
        raw = Decimal(base_price) * self.multiplier * Decimal(size_multiplier)
        return quantize_to_step(raw, self._rounding_step())

    def _rounding_step(self):
        settings = DeliveryPricingSettings.load()
        return settings.rounding_step


class DeliveryLocation(models.Model):
    """A Nigerian State + LGA pair, assigned to exactly one zone.

    Used to pick the pricing zone at checkout. The customer still types their
    real street address separately for the courier.

    latitude/longitude come from the open LGA dataset and are what the distance
    bands are computed from. zone_source records whether the current zone was
    chosen by distance or set by hand, so reassigning never overwrites a
    deliberate override.
    """

    SOURCE_AUTO = 'auto'
    SOURCE_MANUAL = 'manual'
    SOURCE_CHOICES = [
        (SOURCE_AUTO, 'Assigned by distance'),
        (SOURCE_MANUAL, 'Set by hand'),
    ]

    state = models.CharField(max_length=80, db_index=True)
    lga = models.CharField(max_length=120)
    zone = models.ForeignKey(DeliveryZone, on_delete=models.CASCADE, related_name='locations')
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    distance_km = models.DecimalField(
        max_digits=8, decimal_places=1, null=True, blank=True,
        help_text='Distance from the base location, recalculated on demand.',
    )
    zone_source = models.CharField(
        max_length=10, choices=SOURCE_CHOICES, default=SOURCE_AUTO,
        help_text='Locations set by hand are never overwritten when zones are '
                  'reassigned from the base location.',
    )
    is_active = models.BooleanField(
        default=True,
        help_text='Uncheck to hide this LGA at checkout without deleting it.',
    )

    class Meta:
        ordering = ['state', 'lga']
        unique_together = [('state', 'lga')]
        indexes = [models.Index(fields=['state'], name='delivery_loc_state_idx')]

    def __str__(self):
        return f'{self.lga}, {self.state}'

    @property
    def is_manually_zoned(self):
        return self.zone_source == self.SOURCE_MANUAL


class MajorCity(models.Model):
    """
    A well-known city within a state, offered alongside the LGA dropdown.

    Deliberately NOT a full town database - just the capital plus the major
    commercial cities customers actually recognise. Complements the LGA list
    rather than replacing it: the customer can pick an LGA, a city, or both.

    zone is optional. When set, it wins over the LGA's zone at checkout, which
    lets the owner price a city differently from the wider LGA around it. When
    blank, the LGA's zone is used.
    """

    KIND_CITY = 'city'
    KIND_TOWN = 'town'
    KIND_DISTRICT = 'district'
    KIND_AREA = 'area'
    KIND_CHOICES = [
        (KIND_CITY, 'City'),
        (KIND_TOWN, 'Town'),
        (KIND_DISTRICT, 'District'),
        (KIND_AREA, 'Area / community'),
    ]

    state = models.CharField(max_length=80, db_index=True)
    city = models.CharField(max_length=120)
    kind = models.CharField(
        max_length=12, choices=KIND_CHOICES, default=KIND_CITY,
        help_text='How this place is described. Districts and areas are shown '
                  'nested under the city they belong to.',
    )
    parent = models.ForeignKey(
        'self', null=True, blank=True, on_delete=models.CASCADE, related_name='children',
        help_text='The city this district or area sits inside. Leave blank for a '
                  'city or town. Ekpan, for example, is a district of Warri.',
    )
    zone = models.ForeignKey(
        DeliveryZone,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='cities',
        help_text='Leave blank to use the LGA zone instead. Set it to price this '
                  'city differently from the rest of its LGA.',
    )
    lga = models.ForeignKey(
        DeliveryLocation,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='cities',
        help_text='The LGA this city sits in. Used at checkout so the customer '
                  'cannot pick a city and an LGA that do not belong together.',
    )
    is_active = models.BooleanField(
        default=True,
        help_text='Uncheck to hide this city at checkout without deleting it.',
    )
    is_default = models.BooleanField(
        default=True,
        help_text='Comes from the built-in list. Places the owner adds by hand are '
                  'never removed when the built-in list changes.',
    )
    sort_order = models.PositiveIntegerField(default=0)

    # --- Sourcing and review (Location Picker, Phase 1) -------------------
    # A town-to-LGA link drives a delivery price, so every curated row must
    # carry where it came from and whether a human has signed it off. Nothing
    # here is cosmetic: an unreviewed state never reaches a customer, because
    # a plausible-looking but wrong row is worse than an absent one.
    source_url = models.URLField(
        max_length=500, blank=True, default='',
        help_text='The page this entry was taken from. Required before a list '
                  'can be marked reviewed.',
    )
    population = models.IntegerField(
        null=True, blank=True,
        help_text='Sourced population, for ordering by size only where a '
                  'source supports it. Never a ranking on its own.',
    )
    confidence = models.CharField(
        max_length=12,
        choices=[
            ('verified', 'Verified - two independent sources agree'),
            ('likely', 'Likely - one source, no conflict found'),
            ('unverified', 'Unverified - unsourced, must not be shown'),
        ],
        default='unverified',
    )
    is_reviewed = models.BooleanField(
        default=False,
        help_text='An admin has checked this row against its source. Only '
                  'reviewed rows reach a customer.',
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='+',
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['state', 'sort_order', 'city']
        unique_together = [('state', 'city')]
        verbose_name_plural = 'Major Cities'

    def __str__(self):
        return f'{self.city}, {self.state}'


class Town(models.Model):
	"""
	A town, district or neighbourhood INSIDE a curated city.

	The LGA lives here, not on the city. A city such as Warri is a metro that
	spans several LGAs, so pinning one LGA on the city would be wrong for at
	least some of its towns. Each town states the LGA it actually sits in, and
	that is what the price is banded on.

	The link is required (null=False on the FK): a town with no LGA has no
	distance and therefore no price, which is exactly the state that must be
	impossible to save.

	Everything else about it - coordinates, a zone override, ordering, the
	source it came from and whether a human has signed it off - mirrors
	MajorCity so the two are reviewed the same way, through the same file.
	"""

	KIND_TOWN = 'town'
	KIND_DISTRICT = 'district'
	KIND_AREA = 'area'
	KIND_CHOICES = [
		(KIND_TOWN, 'Town'),
		(KIND_DISTRICT, 'District'),
		(KIND_AREA, 'Area / community'),
	]

	city = models.ForeignKey(
		MajorCity, on_delete=models.CASCADE, related_name='towns',
		help_text='The curated city this town sits inside.',
	)
	name = models.CharField(max_length=120)
	kind = models.CharField(
		max_length=12, choices=KIND_CHOICES, default=KIND_TOWN,
		help_text='How this place is described at checkout.',
	)
	# DELIBERATELY not blank/null: see the class docstring. A town that cannot
	# name its LGA cannot be priced.
	lga = models.ForeignKey(
		DeliveryLocation, on_delete=models.PROTECT, related_name='towns',
		help_text='The LGA this town actually belongs to.',
	)
	latitude = models.DecimalField(
		max_digits=9, decimal_places=6, null=True, blank=True,
	)
	longitude = models.DecimalField(
		max_digits=9, decimal_places=6, null=True, blank=True,
	)
	# Optional hard override. When set it wins over both the city's own link
	# and the LGA band, which is how a deliberately mispriced place (an island,
	# a military estate) is expressed without lying about its geography.
	zone = models.ForeignKey(
		DeliveryZone, on_delete=models.SET_NULL, null=True, blank=True,
		related_name='towns',
		help_text='Leave blank to use the LGA band. Set it to price this town '
				'differently from the rest of its LGA.',
	)
	sort_order = models.PositiveIntegerField(default=0)
	source_url = models.URLField(max_length=500, blank=True, default='')
	confidence = models.CharField(
		max_length=12,
		choices=[
			('verified', 'Verified - two independent sources agree'),
			('likely', 'Likely - one source, no conflict found'),
			('unverified', 'Unverified - unsourced, must not be shown'),
		],
		default='unverified',
	)
	is_reviewed = models.BooleanField(default=False)
	is_active = models.BooleanField(
		default=True,
		help_text='Untick to hide this town from checkout without deleting it.',
	)
	needs_decision = models.BooleanField(
		default=False,
		help_text='Sources disagree about this town\'s LGA, or no source was '
				'found. Set aside for a human, never shown to customers.',
	)

	class Meta:
		ordering = ['sort_order', 'name']
		unique_together = [('city', 'name')]
		verbose_name_plural = 'Towns'

	def __str__(self):
		return f'{self.name} ({self.city.city})'


class LocationAuditLog(models.Model):
	"""
	Who changed a curated city or town, and what it was before.

	The lists drive prices, so an unexplained change is indistinguishable from
	a silent price change. This is the record that makes the two separable.
	Append-only, like the ledger rows it sits beside.
	"""

	ACTION_CREATE = 'create'
	ACTION_UPDATE = 'update'
	ACTION_DELETE = 'delete'
	ACTION_REVIEW = 'review'
	ACTION_CHOICES = [
		(ACTION_CREATE, 'Created'),
		(ACTION_UPDATE, 'Updated'),
		(ACTION_DELETE, 'Deleted'),
		(ACTION_REVIEW, 'Marked reviewed'),
	]

	app_label = models.CharField(max_length=40)
	model_name = models.CharField(max_length=40)
	object_id = models.CharField(max_length=64)
	state = models.CharField(max_length=80, blank=True, default='')
	city = models.CharField(max_length=120, blank=True, default='')
	town = models.CharField(max_length=120, blank=True, default='')
	action = models.CharField(max_length=10, choices=ACTION_CHOICES)
	changes = models.JSONField(default=dict, blank=True)
	actor = models.ForeignKey(
		settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
		null=True, blank=True, related_name='+',
	)
	created_at = models.DateTimeField(auto_now_add=True)

	class Meta:
		ordering = ['-created_at', '-pk']
		verbose_name = 'Location audit entry'

	def __str__(self):
		return f'{self.get_action_display()} {self.model_name}#{self.object_id}'


class DeliverySizeRule(models.Model):
	"""Price multiplier for a product size.

	Seeded from the size choices on Product so the two stay in step, but kept
	as its own editable row so the owner can change the numbers.
	"""

	size = models.CharField(max_length=10, choices=Product.SIZE_CHOICES, unique=True)
	multiplier = models.DecimalField(
		max_digits=5,
		decimal_places=2,
		default=Decimal('1.00'),
		validators=[MinValueValidator(Decimal('0.01'))],
	)
	sort_order = models.PositiveIntegerField(default=0)

	class Meta:
		ordering = ['sort_order', 'id']
		verbose_name = 'Size Multiplier'
		verbose_name_plural = 'Size Multipliers'

	def __str__(self):
		return f'{self.get_size_display()} (x{self.multiplier})'


class DeliveryState(models.Model):
	"""
	Per-state on/off switch for checkout.

	A state only appears at checkout when it is active. Ticking it makes all of
	its active LGAs and cities available; individual LGAs and cities inside it
	can still be switched off on their own.
	"""

	name = models.CharField(max_length=80, unique=True)
	is_active = models.BooleanField(
		default=False,
		help_text='Tick to offer this state at checkout.',
	)

	class Meta:
		ordering = ['name']
		verbose_name = 'Delivery State'
		verbose_name_plural = 'Delivery States'

	def __str__(self):
		return self.name


class DeliveryPricingSettings(models.Model):
	"""Singleton holding the one number the owner actually sets.

	base_price is the delivery cost of a SMALL item inside Zone 1 (Ekpan).
	Everything else in the pricing table is calculated from it.
	"""

	base_price = models.DecimalField(
		max_digits=10,
		decimal_places=2,
		default=Decimal('3000.00'),
		validators=[MinValueValidator(Decimal('0.00'))],
		help_text='Delivery cost for a SMALL item delivered to the base location below. '
				'All other prices are calculated from this number.',
	)
	base_state = models.CharField(
		max_length=80, blank=True, default='Delta',
		help_text='State the store is based in.',
	)
	base_lga = models.CharField(
		max_length=120, blank=True, default='Warri South',
		help_text='LGA of the base location. Distances are measured from here.',
	)
	base_city = models.CharField(
		max_length=120, blank=True, default='',
		help_text='Optional: the main town/city within the base LGA, e.g. Ekpan.',
	)
	base_latitude = models.DecimalField(
		max_digits=9, decimal_places=6, null=True, blank=True,
		help_text='Filled in automatically from the base LGA.',
	)
	base_longitude = models.DecimalField(
		max_digits=9, decimal_places=6, null=True, blank=True,
		help_text='Filled in automatically from the base LGA.',
	)
	auto_assign_zones = models.BooleanField(
		default=True,
		help_text='When on, reassigning zones places every location into the distance '
				'band that covers it. Locations you set by hand are never touched.',
	)
	rounding_step = models.DecimalField(
		max_digits=8,
		decimal_places=2,
		default=Decimal('50.00'),
		validators=[MinValueValidator(Decimal('0.01'))],
		help_text='Final prices are rounded to the nearest multiple of this. '
				'Use 50 for nearest ₦50, 100 for nearest ₦100.',
	)
	updated_at = models.DateTimeField(auto_now=True)

	class Meta:
		verbose_name = 'Delivery Pricing Settings'
		verbose_name_plural = 'Delivery Pricing Settings'

	def __str__(self):
		return 'Delivery pricing settings'

	def save(self, *args, **kwargs):
		# Force a singleton: always update the single existing row.
		self.pk = 1
		super().save(*args, **kwargs)

	@classmethod
	def load(cls):
		obj, _ = cls.objects.get_or_create(pk=1)
		return obj


def quantize_to_step(amount, step):
	"""Round a Decimal to the nearest multiple of step."""
	amount = Decimal(amount)
	step = Decimal(step)
	if step <= 0:
		return amount.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
	steps = (amount / step).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
	return (steps * step).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


class StoreDeliverySettings(models.Model):
    """A shop's own delivery pricing, replacing the platform singleton.

    base_price is the delivery cost of a SMALL item in the shop's first band.
    Every other price is computed from it, from the shop's own bands and from
    the product size. The platform singleton above is retained only so the
    default shop keeps its existing numbers without a data migration; new shops
    use these rows.
    """

    store = models.OneToOneField(
        'stores.Store', on_delete=models.CASCADE, related_name='delivery_settings',
    )
    base_price = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal('3000.00'),
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text='Delivery cost for a SMALL item inside this shop\'s first band. '
                  'Leave the medium/large fields below blank to derive them from '
                  'this price using the size multipliers.',
    )
    base_price_medium = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text='Optional: delivery cost for a MEDIUM item in the first band. '
                  'Falls back to base price x size multiplier when blank.',
    )
    base_price_large = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text='Optional: delivery cost for a LARGE item in the first band. '
                  'Falls back to base price x size multiplier when blank.',
    )
    base_state = models.CharField(max_length=80, blank=True, default='')
    base_lga = models.CharField(max_length=120, blank=True, default='')
    base_city = models.CharField(max_length=120, blank=True, default='')
    base_latitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True,
        help_text='Filled in automatically from the base LGA.',
    )
    base_longitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True,
        help_text='Filled in automatically from the base LGA.',
    )
    auto_assign_bands = models.BooleanField(
        default=True,
        help_text='When on, a destination lands in the band whose distance '
                  'covers it. Assignments you set by hand are never touched.',
    )
    rounding_step = models.DecimalField(
        max_digits=8, decimal_places=2, default=Decimal('50.00'),
        validators=[MinValueValidator(Decimal('0.01'))],
        help_text='Final prices are rounded to the nearest multiple of this.',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Store Delivery Settings'
        verbose_name_plural = 'Store Delivery Settings'

    def base_price_for(self, size):
        """Base delivery price for a given item size in the first band."""
        if size == 'medium' and self.base_price_medium is not None:
            return self.base_price_medium
        if size == 'large' and self.base_price_large is not None:
            return self.base_price_large
        # fallback to small base price x size multiplier
        from .defaults import SIZE_RULES
        mult = Decimal('1.00')
        for spec in SIZE_RULES:
            if spec['size'] == size:
                mult = spec['multiplier']
                break
        return self.base_price * mult

    @classmethod
    def for_store(cls, store, _skip_recalc=False):
        """The settings row for a shop, created on first use.

        A shop with no rows at all inherits the platform's own configuration, so
        a new vendor starts out priceable instead of 500ing at checkout. The
        base numbers come from the platform singleton and the band ladder from
        the global DeliveryZone set, and the shop can then change either.

        Falling back to the singleton also keeps the default shop pricing
        exactly as it did before the tenant layer.

        ``_skip_recalc`` is private: reassign_bands_from_base calls this to read
        the row it is about to repopulate, and without it the two would call each
        other forever.
        """
        if store is None:
            store = get_default_store()
        row, created = cls.objects.get_or_create(store=store)
        if created or not row.base_state:
            # Inherit the platform's base location as well as the ladder. A row
            # with no origin cannot band anything, so an empty base_state would
            # leave the whole shop unpriceable rather than merely unset.
            legacy = DeliveryPricingSettings.load()
            row.base_price = legacy.base_price
            row.rounding_step = legacy.rounding_step
            row.base_state = legacy.base_state
            row.base_lga = legacy.base_lga
            row.base_city = legacy.base_city
            row.base_latitude = legacy.base_latitude
            row.base_longitude = legacy.base_longitude
            row.auto_assign_bands = legacy.auto_assign_zones
            row.save()
        if not StoreDeliveryBand.objects.filter(store=store).exists():
            ensure_default_bands(store)

        # A shop with bands but no per-location assignments is unpriceable:
        # the checkout dropdowns read StoreLocationBand rows, and with none
        # every state, LGA and city comes back empty. Those rows are only ever
        # written by reassign_bands_from_base, which used to require the owner
        # to click "Recalculate zones" by hand - so every shop created after
        # that migration ran shipped with empty dropdowns. Do it here instead,
        # once, so a new vendor is priceable the moment they exist. The base
        # coordinates above are already inherited, so this needs no manual setup.
        if not _skip_recalc and not StoreLocationBand.objects.filter(store=store).exists():
            from .distance import reassign_bands_from_base
            reassign_bands_from_base(store)

        return row


def ensure_default_bands(store):
    """Give a shop the platform's band ladder if it has none of its own.

    Without this a shop created after the backfill migration ran - which is
    every new vendor, and every shop in a test database - would have settings
    but no bands, and nothing anywhere would be priceable. Copying the global
    DeliveryZone ladder keeps a new vendor immediately usable and gives them a
    sensible starting point to customise.
    """
    if StoreDeliveryBand.objects.filter(store=store).exists():
        return []
    created = []
    for zone in DeliveryZone.objects.all().order_by('sort_order', 'id'):
        created.append(StoreDeliveryBand.objects.create(
            store=store,
            name=zone.name,
            multiplier=zone.multiplier,
            max_km=zone.max_km,
            is_available=zone.is_available,
            sort_order=zone.sort_order,
        ))
    return created


class StoreDeliveryBand(models.Model):
    """A distance band belonging to one shop.

    Bands are RELATIVE: each carries a multiplier and an upper distance edge
    measured from that shop's own origin. They are deliberately not assigned to
    destinations up front - a destination's band is computed at checkout, or set
    by hand in StoreLocationBand. Two shops can therefore have completely
    different bands for the same LGA, which is the point: one shop in Lagos and
    one in Warri must not price Warri identically.
    """

    store = models.ForeignKey(
        'stores.Store', on_delete=models.CASCADE, related_name='delivery_bands',
    )
    name = models.CharField(max_length=80)
    multiplier = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal('1.00'),
        validators=[MinValueValidator(Decimal('0.01'))],
    )
    max_km = models.DecimalField(
        max_digits=9, decimal_places=2, null=True, blank=True,
        help_text='Upper distance edge in km from this shop\'s base location. '
                  'Leave empty for the catch-all furthest band.',
    )
    is_available = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['sort_order', 'id']
        verbose_name = 'Store Delivery Band'
        verbose_name_plural = 'Store Delivery Bands'
        constraints = [
            models.UniqueConstraint(fields=['store', 'name'], name='unique_band_name_per_store'),
        ]

    def __str__(self):
        edge = 'catch-all' if self.max_km is None else f'<= {self.max_km} km'
        return f'{self.store}: {self.name} (x{self.multiplier}, {edge})'


class StoreLocationBand(models.Model):
    """Which band a shop prices one destination under.

    This is the per-(shop, destination) row the old global
    DeliveryLocation.zone used to be, and it keeps the old `zone_source` rule:
    a destination whose band was set BY HAND is never recomputed, because the
    owner overriding it is a deliberate act.
    """

    SOURCE_AUTO = 'auto'
    SOURCE_MANUAL = 'manual'
    SOURCE_CHOICES = [
        (SOURCE_AUTO, 'Assigned automatically from distance'),
        (SOURCE_MANUAL, 'Set by hand'),
    ]

    store = models.ForeignKey(
        'stores.Store', on_delete=models.CASCADE, related_name='location_bands',
    )
    location = models.ForeignKey(
        DeliveryLocation, on_delete=models.CASCADE, related_name='store_bands',
    )
    band = models.ForeignKey(
        StoreDeliveryBand, on_delete=models.PROTECT, related_name='location_bands',
    )
    zone_source = models.CharField(
        max_length=10, choices=SOURCE_CHOICES, default=SOURCE_AUTO,
    )
    distance_km = models.DecimalField(
        max_digits=9, decimal_places=1, null=True, blank=True,
        help_text='Cached distance from this shop\'s base location. Recomputed '
                  'when the base moves; pricing uses it, not a global value.',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['location__lga']
        verbose_name = 'Store Location Band'
        verbose_name_plural = 'Store Location Bands'
        constraints = [
            models.UniqueConstraint(
                fields=['store', 'location'], name='unique_band_per_store_location',
            ),
        ]
        indexes = [
            models.Index(fields=['store', 'band'], name='storeloc_store_band_idx'),
        ]

    def __str__(self):
        return f'{self.store}: {self.location.lga} -> {self.band.name}'

    @property
    def is_manual(self):
        return self.zone_source == self.SOURCE_MANUAL


class StoreTownDelivery(models.Model):
    """Towns and areas a specific shop can deliver to.

    State coverage remains the platform's outer switch. Town coverage is an
    optional tighter layer: if a shop has no rows, existing LGA-level delivery
    remains valid; if it has rows, a customer may only choose one of those towns.
    """
    store = models.ForeignKey(
        'stores.Store', on_delete=models.CASCADE, related_name='town_delivery',
    )
    town = models.ForeignKey(
        Town, on_delete=models.CASCADE, related_name='store_coverage',
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['store', 'town'], name='unique_store_town_delivery',
            ),
        ]
        indexes = [
            models.Index(fields=['store', 'is_active'], name='storetown_store_active_idx'),
        ]
        ordering = ['town__city__sort_order', 'town__sort_order', 'town__name']

    def __str__(self):
        return f'{self.store}: {self.town.name}'


class StoreDeliveryState(models.Model):
    """Whether a shop offers a state at checkout.

    Per shop, because a shop in Lagos and a shop in Warri do not deliver to the
    same set of states, and the platform-wide switch can no longer answer that.
    """

    store = models.ForeignKey(
        'stores.Store', on_delete=models.CASCADE, related_name='delivery_states',
    )
    name = models.CharField(max_length=80)
    is_active = models.BooleanField(default=False)

    class Meta:
        ordering = ['name']
        verbose_name = 'Store Delivery State'
        verbose_name_plural = 'Store Delivery States'
        constraints = [
            models.UniqueConstraint(fields=['store', 'name'], name='unique_state_per_store'),
        ]

    def __str__(self):
        return f'{self.store}: {self.name}'

    @property
    def state_row(self):
        return DeliveryState.objects.filter(name__iexact=self.name).first()
