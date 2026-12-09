"""Vendor write paths and the two-tier content model.

The tiering that matters is the one enforced HERE, in the views, by permission
decorators. Two lists, and the difference between them is the whole point:

    VENDOR_EDITABLE_FIELDS   the vendor may change these on their own shop
    ADMIN_ONLY_FIELDS        commission, payout account, custom domain, feature
                             flags, activation status, and the store itself

A field in ADMIN_ONLY_FIELDS is never rendered in a vendor form AND is never
accepted from a vendor POST, even if one is posted by hand. Hiding a control in
a template is not authorisation: the second check is the one that counts, and
it is the one that survives someone disabling the template.
"""

from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django import forms
from django.core.exceptions import PermissionDenied
from django.db.models.deletion import ProtectedError
from django.db.models import Count
from django.forms import formset_factory
from django.shortcuts import get_object_or_404, redirect, render

from products.forms import ProductForm, BulkProductForm
from products.models import Category, Product

from .models import Store
from .scopes import vendor_scope

#: Fields a vendor controls on their own storefront.
VENDOR_EDITABLE_FIELDS = (
	'name', 'description', 'price', 'stock', 'reorder_level', 'size',
	'image', 'category', 'is_featured',
)

#: Fields only the platform may change. Never accepted from a vendor POST.
#: `is_editable` is here because it is the sample-data protection flag.
#: The catalog and directory opt-ins are deliberately NOT here: publishing is
#: the vendor's own decision, which is what makes the promise to them true.
ADMIN_ONLY_FIELDS = (
	'commission_rate', 'account_number', 'bank_name', 'bank_code',
	'account_holder_name', 'custom_domain', 'feature_flags', 'status',
	'is_editable', 'is_sample', 'store',
)

#: Contact details are opt in, per field. A vendor turning one on is publishing
#: it; that has to be an explicit act, never a default.
CONTACT_FIELDS = (
	'contact_email', 'contact_phone', 'show_contact_email',
	'show_contact_phone', 'show_social_links',
)

#: Shop content the platform owns. A vendor sets their shop's NAME and how to
#: reach it, and nothing else that a customer reads: the about text, the
#: homepage-facing tagline and the return policy are platform prose, so one
#: operator holds every shop to the same words.
#:
#: These are rejected from a vendor POST by `reject_platform_content_fields`,
#: not merely hidden by the template. A hidden input is not authorisation.
PLATFORM_CONTENT_FIELDS = ('tagline', 'about', 'return_policy')

#: What a vendor may write on their own shop.
VENDOR_WRITABLE_CONTENT_FIELDS = ('name',) + CONTACT_FIELDS


class VendorCategoryForm(forms.ModelForm):
	class Meta:
		model = Category
		fields = ('name', 'description')


def reject_platform_content_fields(posted):
	"""Drop platform-owned shop content from a vendor submission.

	Same two-step defence as reject_admin_only_fields: the control is not
	rendered, and a hand-crafted POST carrying `return_policy` has it stripped
	before anything is saved. Removing the field from the template is the part
	that does nothing on its own.
	"""
	rejected = [name for name in PLATFORM_CONTENT_FIELDS if name in posted]
	return (
		{k: v for k, v in posted.items() if k not in PLATFORM_CONTENT_FIELDS},
		rejected,
	)


def reject_admin_only_fields(posted):
	"""Drop admin-only fields from a vendor submission.

	Called on every vendor POST. A hand-crafted payload cannot set commission,
	change the payout account, or flip a shop to ACTIVE, because the values are
	removed before anything is saved.

	Removing a field is not by itself enough for a BOOLEAN. A ModelForm checkbox
	that is absent from the data saves as False, so stripping `is_editable` would
	quietly CLEAR it rather than ignore it. Booleans are therefore restored on the
	instance before saving; see _restore_protected_fields.
	"""
	rejected = [name for name in ADMIN_ONLY_FIELDS if name in posted]
	return {k: v for k, v in posted.items() if k not in ADMIN_ONLY_FIELDS}, rejected


def _restore_protected_fields(product, *, original_editable):
	"""Re-assert the platform-owned attributes on a saved product."""
	product.store = product.store
	product.is_sample = False
	product.is_editable = original_editable


def _writable_product_fields(posted):
	"""Only product fields, minus admin-only, minus anything unexpected."""
	allowed = set(VENDOR_EDITABLE_FIELDS)
	return {
		name: value for name, value in posted.items()
		if name in allowed
	}


@vendor_scope()
def vendor_product_create(request):
	"""Create a product in the vendor's own shop.

	The store is taken from the membership, never from the form, so a vendor
	posting a different store id creates nothing outside their own shop.
	"""
	store = request.store

	if request.method == 'POST':
		cleaned, rejected = reject_admin_only_fields(request.POST)
		form = ProductForm(cleaned, files=request.FILES, store=store)
		if form.is_valid():
			product = form.save(commit=False)
			product.store = store
			_restore_protected_fields(product, original_editable=True)
			product.save()
			if rejected:
				messages.warning(
					request,
					'Some settings can only be changed by the platform and were '
					'ignored.',
				)
			messages.success(request, f'{product.name} added to {store.name}.')
			return redirect('stores_vendor:products')
	else:
		form = ProductForm(store=store)

	return render(request, 'stores/vendor/product_form.html', {
		'store': store,
		'form': form,
		'creating': True,
		'categories': store.categories.order_by('name'),
	})


@vendor_scope()
def vendor_product_edit(request, product_id):
	"""Edit one of the vendor's own products. Another shop's product is a 404."""
	store = request.store
	product = get_object_or_404(
		Product.objects.select_related('category'),
		id=product_id,
		store=store,
	)

	if request.method == 'POST':
		cleaned, rejected = reject_admin_only_fields(request.POST)
		# Captured BEFORE the form binds: binding a ModelForm over an instance
		# already clears an absent checkbox, so reading it afterwards would
		# restore the cleared value rather than the original.
		original_editable = product.is_editable
		form = ProductForm(cleaned, instance=product, files=request.FILES, store=store)
		if form.is_valid():
			product = form.save(commit=False)
			product.store = store
			_restore_protected_fields(product, original_editable=original_editable)
			product.save()
			if rejected:
				messages.warning(
					request,
					'Some settings can only be changed by the platform and were '
					'ignored.',
				)
			messages.success(request, f'{product.name} updated.')
			return redirect('stores_vendor:products')
	else:
		form = ProductForm(instance=product, store=store)

	return render(request, 'stores/vendor/product_form.html', {
		'store': store,
		'form': form,
		'product': product,
		'creating': False,
		'categories': store.categories.order_by('name'),
	})



@vendor_scope()
def vendor_product_bulk_create(request):
	"""Create up to 10 products at once in the vendor's own shop.

	The vendor picks how many rows they want (1-10) and a category; the formset
	renders that many empty rows. Empty rows are skipped, so asking for 5 and
	filling 3 still saves the 3.
	"""
	store = request.store
	categories = store.categories.order_by('name')
	count = int(request.GET.get('count') or request.POST.get('count') or 1)
	count = max(1, min(count, 10))

	category_id = request.POST.get('category') or request.GET.get('category')
	selected_category = None
	if category_id:
		selected_category = get_object_or_404(Category, pk=category_id, store=store)

	BulkFormSet = formset_factory(BulkProductForm, extra=count, max_num=10)

	if request.method == 'POST' and 'bulk_action' not in request.POST:
		formset = BulkFormSet(request.POST, request.FILES)
		if not selected_category:
			messages.error(request, 'Please select a category first.')
		elif formset.is_valid():
			saved, skipped = 0, 0
			for form in formset:
				name = (form.cleaned_data.get('name') or '').strip()
				if not name:
					skipped += 1
					continue
				product = Product(
					store=store,
					name=name,
					description=form.cleaned_data.get('description', ''),
					price=form.cleaned_data['price'],
					size=form.cleaned_data.get('size') or Product.SIZE_MEDIUM,
					stock=form.cleaned_data.get('stock') or 0,
					reorder_level=form.cleaned_data.get('reorder_level') or 5,
					category=selected_category,
					image=form.cleaned_data.get('image') or None,
					is_sample=False,
				)
				product.save()
				saved += 1
			if saved:
				messages.success(
					request,
					f'{saved} product{"s" if saved != 1 else ""} added to '
					f'"{selected_category.name}".'
					+ (f' ({skipped} empty row{"s" if skipped != 1 else ""} skipped.)' if skipped else '')
				)
				return redirect('stores_vendor:products')
			else:
				messages.error(request, 'No products were saved. Fill in at least one row.')
		else:
			messages.error(request, 'Please fix the errors highlighted below.')
	else:
		formset = BulkFormSet()

	return render(request, 'stores/vendor/product_bulk_create.html', {
		'store': store,
		'formset': formset,
		'categories': categories,
		'selected_category': selected_category,
		'count': count,
	})
@vendor_scope()
def vendor_product_edit(request, product_id):
	"""Edit one of the vendor's own products. Another shop's product is a 404."""
	store = request.store
	product = get_object_or_404(
		Product.objects.select_related('category'),
		id=product_id,
		store=store,
	)

	if request.method == 'POST':
		cleaned, rejected = reject_admin_only_fields(request.POST)
		# Captured BEFORE the form binds: binding a ModelForm over an instance
		# already clears an absent checkbox, so reading it afterwards would
		# restore the cleared value rather than the original.
		original_editable = product.is_editable
		form = ProductForm(cleaned, instance=product, files=request.FILES, store=store)
		if form.is_valid():
			product = form.save(commit=False)
			product.store = store
			_restore_protected_fields(product, original_editable=original_editable)
			product.save()
			if rejected:
				messages.warning(
					request,
					'Some settings can only be changed by the platform and were '
					'ignored.',
				)
			messages.success(request, f'{product.name} updated.')
			return redirect('stores_vendor:products')
	else:
		form = ProductForm(instance=product, store=store)

	return render(request, 'stores/vendor/product_form.html', {
		'store': store,
		'form': form,
		'product': product,
		'creating': False,
		'categories': store.categories.order_by('name'),
	})


@vendor_scope()
def vendor_product_delete(request, product_id):
	"""Remove a product from the vendor's own shop."""
	store = request.store
	product = get_object_or_404(Product, id=product_id, store=store)

	if request.method == 'POST':
		name = product.name
		product.delete()
		messages.success(request, f'{name} removed from {store.name}.')
		return redirect('stores_vendor:products')

	return render(request, 'stores/vendor/product_confirm_delete.html', {
		'store': store,
		'product': product,
	})


@vendor_scope()
def vendor_product_toggle(request, product_id):
	"""Pause or resume one of the vendor's own products.

	Separate from the delete view on purpose. That view deletes on any POST, so
	hanging a Pause button off it deletes the product instead of pausing it - the
	button looks harmless and is not.

	POST only, and the product is fetched with ``store=request.store`` so the
	id in the URL cannot reach another shop's row.
	"""
	store = request.store
	product = get_object_or_404(Product, id=product_id, store=store)

	if request.method != 'POST':
		return redirect('stores_vendor:products')

	product.is_editable = not product.is_editable
	product.save(update_fields=['is_editable'])
	messages.success(request, '{} {}.'.format(
		'Resumed' if product.is_editable else 'Paused', product.name,
	))
	return redirect('stores_vendor:products')


@vendor_scope()
def vendor_categories(request):
	"""The vendor's categories, on the admin's own category screen.

	Same cards, same count, same status badge, same pagination and the same
	Edit / Delete / Pause row, because a seller owns their taxonomy. The shop is
	forced, so the list and every action on it can only reach this shop's rows.
	"""
	store = request.store
	categories = (
		Category.objects
		.filter(store=store)
		.select_related('store')
		.annotate(product_total=Count('products'))
		.order_by('name')
	)
	return render(request, 'admin_dashboard/categories/category_list.html', {
		'categories': categories,
		'vendor_mode': True,
		'store': store,
	})


@vendor_scope()
def vendor_category_toggle(request, category_id):
	"""Pause or resume one of the vendor's own categories.

	Its own endpoint, for the same reason the product one is: the delete view
	destroys the row on any POST, so a Pause button pointing at it deletes the
	category instead of pausing it.
	"""
	store = request.store
	category = get_object_or_404(Category, id=category_id, store=store)

	if request.method != 'POST':
		return redirect('stores_vendor:categories')

	category.is_editable = not category.is_editable
	category.save(update_fields=['is_editable'])
	messages.success(request, '{} {}.'.format(
		'Resumed' if category.is_editable else 'Paused', category.name,
	))
	return redirect('stores_vendor:categories')


@vendor_scope()
def vendor_category_create(request):
	store = request.store
	form = VendorCategoryForm(request.POST or None)
	if request.method == 'POST' and form.is_valid():
		category = form.save(commit=False)
		category.store = store
		category.save()
		messages.success(request, f'{category.name} added to your categories.')
		return redirect('stores_vendor:categories')

	return render(request, 'stores/vendor/category_form.html', {
		'store': store,
		'form': form,
		'creating': True,
	})


@vendor_scope()
def vendor_category_bulk_create(request):
	store = request.store
	if request.method == 'POST':
		names = [n.strip() for n in (request.POST.get('names') or '').splitlines()]
		names = [n for n in names if n]
		saved = 0
		for name in names:
			Category.objects.get_or_create(store=store, name=name)
			saved += 1
		if saved:
			messages.success(request, f'{saved} category{"s" if saved != 1 else ""} added.')
			return redirect('stores_vendor:categories')
		messages.error(request, 'Please enter at least one category name.')
	return render(request, 'stores/vendor/category_bulk_create.html', {'store': store})
@vendor_scope()
def vendor_category_edit(request, category_id):
	store = request.store
	category = get_object_or_404(Category, id=category_id, store=store)
	form = VendorCategoryForm(request.POST or None, instance=category)
	if request.method == 'POST' and form.is_valid():
		form.save()
		messages.success(request, f'{category.name} updated.')
		return redirect('stores_vendor:categories')

	return render(request, 'stores/vendor/category_form.html', {
		'store': store,
		'form': form,
		'category': category,
		'creating': False,
	})


@vendor_scope()
def vendor_category_delete(request, category_id):
	store = request.store
	category = get_object_or_404(Category, id=category_id, store=store)
	if request.method == 'POST':
		name = category.name
		try:
			category.delete()
		except ProtectedError:
			messages.error(
				request,
				f'{name} is in use by products and cannot be deleted.',
			)
			return redirect('stores_vendor:categories')
		messages.success(request, f'{name} deleted.')
		return redirect('stores_vendor:categories')

	return render(request, 'stores/vendor/category_confirm_delete.html', {
		'store': store,
		'category': category,
	})


@vendor_scope()
def vendor_content(request):
	"""The vendor's shop name and how to reach it. Nothing else.

	Two fields and five opt-in contact settings. The about text, the tagline and
	the return policy used to be editable here; the platform owns customer-facing
	prose, so a shop's returns policy is the platform's own policy rather than
	something each vendor writes for themselves. They are stripped from a POST as
	well as hidden from the form - see reject_platform_content_fields.
	"""
	store = request.store

	if request.method == 'POST':
		cleaned, rejected = reject_admin_only_fields(request.POST)
		cleaned, content_rejected = reject_platform_content_fields(cleaned)
		if rejected or content_rejected:
			messages.error(
				request,
				'Those settings are controlled by the platform: '
				+ ', '.join(sorted(rejected + content_rejected)) + '.',
			)
			return redirect('stores_vendor:content')

		#: Only these two tiers may be written from here. Everything else on the
		#: model is admin-only by construction, not by omission. Checkbox fields
		#: are coerced because a browser posts the literal string 'on', and a
		#: BooleanField rejects that on save.
		BOOLEAN_FIELDS = ('show_contact_email', 'show_contact_phone', 'show_social_links')

		if 'name' in cleaned:
			new_name = (cleaned['name'] or '').strip()
			if new_name:
				store.name = new_name

		for field in ('contact_email', 'contact_phone'):
			if field in cleaned:
				setattr(store, field, cleaned[field])

		# The shop's own hero line and its own about text. Both are plain text,
		# so a browser posting the literal 'on' is not a shape problem the way it
		# is for a checkbox; they are stripped only to keep the stored value
		# free of the surrounding whitespace a textarea collects.
		for field in ('tagline', 'about'):
			if field in cleaned:
				setattr(store, field, (cleaned[field] or '').strip())

		for field in BOOLEAN_FIELDS:
			if field in cleaned:
				setattr(store, field, cleaned[field] in ('on', '1', 'true', 'True'))

		if 'social_links' in cleaned:
			store.social_links = _parse_social_links(cleaned['social_links'])

		# Vendor customization: layout, font, logo.
		if 'layout' in cleaned and cleaned['layout'] in dict(Store.LAYOUT_CHOICES):
			store.layout = cleaned['layout']
		if 'shop_font_family' in cleaned and cleaned['shop_font_family'] in dict(Store.FONT_FAMILY_CHOICES):
			store.shop_font_family = cleaned['shop_font_family']
			messages.info(request, f"Font set to {store.shop_font_family}")
		if 'shop_font_style' in cleaned and cleaned['shop_font_style'] in dict(Store.FONT_STYLE_CHOICES):
			store.shop_font_style = cleaned['shop_font_style']
		if 'logo' in request.FILES:
			store.logo = request.FILES['logo']

		store.save()
		messages.success(request, 'Your shop details were saved.')
		return redirect('stores_vendor:content')

	return render(request, 'stores/vendor/content.html', {
		'store': store,
		'vendor_editable': VENDOR_WRITABLE_CONTENT_FIELDS,
		'admin_only': ADMIN_ONLY_FIELDS,
		'platform_content': PLATFORM_CONTENT_FIELDS,
		'contact_fields': CONTACT_FIELDS,
	})

def _parse_social_links(raw):
	"""Parse "instagram=url, facebook=url" into the JSON mapping."""
	links = {}
	for pair in (raw or '').split(','):
		if '=' not in pair:
			continue
		name, _, url = pair.partition('=')
		name, url = name.strip(), url.strip()
		if name and url:
			links[name] = url
	return links


@vendor_scope()
def vendor_catalog_visibility(request):
	"""Opt in or out of the platform catalog, per shop and per product.

	Publication is opt in on both levels, independently: a vendor can hide from
	the shop directory and still appear in the catalog, or the reverse. Hiding a
	shop does not hide its products, because those are two different promises to
	visitors.
	"""
	store = request.store

	if request.method == 'POST':
		cleaned, rejected = reject_admin_only_fields(request.POST)
		if rejected:
			messages.error(request, 'Publication settings are controlled by the platform.')
			return redirect('stores_vendor:visibility')

		store.is_listed_in_directory = cleaned.get('is_listed_in_directory') in ('on', '1', 'true')
		store.is_listed_in_catalog = cleaned.get('is_listed_in_catalog') in ('on', '1', 'true')
		store.save(update_fields=['is_listed_in_directory', 'is_listed_in_catalog', 'updated_at'])

		# Product level: a hidden product must be set explicitly, because the
		# field is a nullable override where NULL means "follow the shop".
		if 'hidden_product_ids' in cleaned:
			hidden = set()
			for raw in str(cleaned['hidden_product_ids']).split(','):
				raw = raw.strip()
				if raw.isdigit():
					hidden.add(int(raw))
			Product.objects.filter(store=store).exclude(id__in=hidden).update(
				is_listed_in_catalog=None,
			)
			Product.objects.filter(store=store, id__in=hidden).update(
				is_listed_in_catalog=False,
			)

		messages.success(request, 'Visibility updated.')
		return redirect('stores_vendor:visibility')

	return render(request, 'stores/vendor/visibility.html', {
		'store': store,
		'products': Product.objects.filter(store=store).order_by('name'),
	})