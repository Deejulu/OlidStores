from django.db import models
from django.utils.text import slugify
from django.urls import reverse
from django.conf import settings
from stores.scopes import StoreScopedManager
from django.core.validators import MinValueValidator, MaxValueValidator


def _compress_image_field(instance, field_name, max_size=(1200, 1200), quality=85):
    """
    Resize and compress an ImageField before it is saved to storage.
    Only processes new uploads (uncommitted files); existing DB records are skipped.
    Converts to JPEG to maximise compression. Transparent PNGs get a white background.
    """
    field = getattr(instance, field_name)
    # _committed is False only when a new file has been assigned but not yet saved
    if not field or getattr(field, '_committed', True):
        return
    img = None
    try:
        from PIL import Image
        from io import BytesIO
        from django.core.files.uploadedfile import InMemoryUploadedFile

        field.seek(0)

        img = Image.open(field)
        # Flatten transparency to white background
        if img.mode in ('RGBA', 'P', 'LA'):
            bg = Image.new('RGB', img.size, (255, 255, 255))
            if img.mode == 'RGBA':
                bg.paste(img, mask=img.split()[3])
            else:
                bg.paste(img.convert('RGBA'), mask=img.convert('RGBA').split()[3])
            img = bg
        elif img.mode != 'RGB':
            img = img.convert('RGB')

        img.thumbnail(max_size, Image.LANCZOS)

        output = BytesIO()
        img.save(output, format='JPEG', quality=quality, optimize=True)
        output.seek(0)
        size = output.getbuffer().nbytes

        original_name = getattr(field, 'name', 'image')
        base_name = original_name.rsplit('.', 1)[0] if '.' in original_name else original_name
        new_name = f"{base_name}.jpg"

        setattr(instance, field_name, InMemoryUploadedFile(
            output, 'ImageField', new_name, 'image/jpeg', size, None
        ))
    except Exception:
        pass  # Never break a save due to compression failure
    finally:
        if img:
            img.close()
        field.seek(0)


class Category(models.Model):
	objects = StoreScopedManager()
	# Categories are per-vendor: each shop owns its own taxonomy. Uniqueness is
	# therefore per store, not global, so two shops can both have "Phones".
	store = models.ForeignKey('stores.Store', on_delete=models.CASCADE, related_name='categories')
	name = models.CharField(max_length=100)
	slug = models.SlugField(max_length=100, blank=True)
	description = models.TextField(blank=True)
	is_editable = models.BooleanField(default=True)
	is_sample = models.BooleanField(default=False, db_index=True, help_text='Marks categories created by the sample data tool')

	class Meta:
		verbose_name_plural = "Categories"
		ordering = ['name']
		constraints = [
			models.UniqueConstraint(fields=['store', 'name'], name='unique_category_name_per_store'),
			models.UniqueConstraint(fields=['store', 'slug'], name='unique_category_slug_per_store'),
		]

	def save(self, *args, **kwargs):
		if not self.slug:
			base = slugify(self.name)
			slug = base
			counter = 1
			qs = Category.objects.filter(store=self.store)
			if self.pk:
				qs = qs.exclude(pk=self.pk)
			while qs.filter(slug=slug).exists():
				slug = f"{base}-{counter}"
				counter += 1
			self.slug = slug
		super().save(*args, **kwargs)

	def __str__(self):
		return self.name

	def can_edit(self, user):
		"""Check if user has permission to edit this category

		Staff-only, and retained for that. Vendor access goes through
		`can_manage`, which is membership-based; do not widen this one.
		"""
		return user.is_staff and self.is_editable

	def can_manage(self, user):
		"""Whether `user` may manage this category in its own shop.

		Membership-based rather than role-based, and deliberately NOT derived
		from `Store.owner`. A person may sell on one shop and buy from another,
		so the single global role field cannot express vendor access.
		"""
		if not user or not user.is_authenticated:
			return False
		return StoreMembership.objects.filter(
			user=user, store_id=self.store_id,
		).exists()

class Product(models.Model):
    objects = StoreScopedManager()
    SIZE_SMALL = 'small'
    SIZE_MEDIUM = 'medium'
    SIZE_LARGE = 'large'
    SIZE_CHOICES = [
        (SIZE_SMALL, 'Small'),
        (SIZE_MEDIUM, 'Medium'),
        (SIZE_LARGE, 'Large'),
    ]
    # Order matters: delivery pricing uses the LARGEST size present in a cart.
    SIZE_WEIGHT = {SIZE_SMALL: 1, SIZE_MEDIUM: 2, SIZE_LARGE: 3}

    name = models.CharField(max_length=200)
    store = models.ForeignKey('stores.Store', on_delete=models.CASCADE, related_name='products')
    description = models.TextField()
    price = models.DecimalField(max_digits=10, decimal_places=2)
    size = models.CharField(
        max_length=10,
        choices=SIZE_CHOICES,
        default=SIZE_MEDIUM,
        db_index=True,
        help_text='Set by staff. Drives the delivery price multiplier at checkout.',
    )
    is_editable = models.BooleanField(default=True)
    is_sample = models.BooleanField(default=False, help_text='Marks products created by the sample data tool')
    stock = models.IntegerField(default=0)
    reorder_level = models.IntegerField(default=5, help_text='Alert when stock reaches this level')
    # PROTECT, not CASCADE: a category is a shop's taxonomy, and deleting one
    # must never mass-delete that shop's products.
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name='products')
    image = models.ImageField(upload_to='products/', blank=True, null=True)
    # Uniqueness is per store: shop URLs are /shops/<slug>/product/<slug>/, so
    # two shops may each have their own "blue-shirt".
    slug = models.SlugField(max_length=200, blank=True)
    # Per-product override of the store's catalog opt in. NULL means "inherit
    # from the store", so a vendor can list the whole shop and hide one item.
    is_listed_in_catalog = models.BooleanField(
        null=True,
        blank=True,
        help_text='NULL inherits the store setting. FALSE hides this product '
                  'from the platform catalog at /catalog/.',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(fields=['store', 'slug'], name='unique_product_slug_per_store'),
        ]
        indexes = [
            models.Index(fields=['-created_at'], name='product_created_desc'),
            models.Index(fields=['category', '-created_at'], name='product_cat_created'),
            models.Index(fields=['stock'], name='product_stock'),
            models.Index(fields=['price'], name='product_price'),
            models.Index(fields=['-price'], name='product_price_desc'),
            models.Index(fields=['store', '-created_at'], name='product_store_created'),
        ]

    def save(self, *args, **kwargs):
        if not self.slug:
            base_slug = slugify(self.name)
            slug = base_slug
            counter = 1
            qs = Product.objects.filter(store=self.store)
            if self.pk:
                qs = qs.exclude(pk=self.pk)
            while qs.filter(slug=slug).exists():
                slug = f"{base_slug}-{counter}"
                counter += 1
            self.slug = slug
        _compress_image_field(self, 'image', max_size=(1200, 1200))
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse('products:product_detail', args=[self.slug])

    def is_in_stock(self):
        return self.stock > 0

    def low_stock_warning(self):
        if self.stock <= 5:
            return f"Low stock: Only {self.stock} left!"
        return ""

    def __str__(self):
        return self.name

    def can_edit(self, user):
        """Check if user has permission to edit this product

        Staff-only, and retained for that. Vendor access goes through
        `can_manage`, which is membership-based.
        """
        return user.is_staff and self.is_editable

    def can_manage(self, user):
        """Whether `user` may manage this product in its own shop.

        Membership-based rather than role-based, and deliberately NOT derived
        from `Store.owner`. A person may sell on one shop and buy from another,
        so the single global role field cannot express vendor access.
        """
        if not user or not user.is_authenticated:
            return False
        return StoreMembership.objects.filter(
            user=user, store_id=self.store_id,
        ).exists()

    def average_rating(self):
        """Calculate average rating from reviews"""
        reviews = self.reviews.all()
        if reviews.exists():
            return round(sum(r.rating for r in reviews) / reviews.count(), 1)
        return 0

    def review_count(self):
        """Get total number of reviews"""
        return self.reviews.count()

    def needs_restock(self):
        """Check if product needs restocking"""
        return self.stock <= self.reorder_level

    @property
    def primary_image(self):
        """Get the primary image for the product (main image or first additional image).
        
        Trusts that if an image field has a name, the file exists in storage.
        Avoids making HTTP calls to Supabase to verify existence on every render.
        """
        if self.image and getattr(self.image, 'name', None):
            return self.image

        # Use .all() to respect prefetch_related cache from product listing queries
        for pi in self.images.all():
            if pi.image and getattr(pi.image, 'name', None):
                return pi.image

        return None

class ProductVariant(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='variants')
    name = models.CharField(max_length=100)
    additional_price = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    stock = models.IntegerField(default=0)

    def __str__(self):
        return f"{self.product.name} - {self.name}"

from django.core.exceptions import ValidationError
from stores.models import StoreMembership

class ProductImage(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='images')
    image = models.ImageField(upload_to='products/')

    class Meta:
        ordering = ['id']

    def clean(self):
        # Enforce maximum of 3 images per product
        if not self.pk:
            existing = ProductImage.objects.filter(product=self.product).count()
            if existing >= 3:
                raise ValidationError('A product may have up to 3 images.')

    def save(self, *args, **kwargs):
        self.clean()
        _compress_image_field(self, 'image', max_size=(1200, 1200))
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Image for {self.product.name}"


class ProductReview(models.Model):
	"""Customer reviews and ratings for products"""
	product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='reviews')
	user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
	rating = models.IntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
	title = models.CharField(max_length=200)
	review_text = models.TextField()
	verified_purchase = models.BooleanField(default=False)
	helpful_count = models.IntegerField(default=0)
	created_at = models.DateTimeField(auto_now_add=True)
	updated_at = models.DateTimeField(auto_now=True)

	class Meta:
		ordering = ['-created_at']
		unique_together = ['product', 'user']  # One review per user per product
		indexes = [
			models.Index(fields=['product', '-created_at'], name='review_product_created'),
		]

	def __str__(self):
		return f"{self.user.username} - {self.product.name} ({self.rating}★)"


class ReviewHelpful(models.Model):
    """Track which users found reviews helpful"""
    review = models.ForeignKey(ProductReview, on_delete=models.CASCADE, related_name='helpful_votes')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ['review', 'user']

    def __str__(self):
        return f"{self.user.username} found review helpful"
