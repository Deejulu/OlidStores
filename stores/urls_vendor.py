from django.urls import path

from . import (
    communication_views,
    onboarding_views,
    vendor_payout_views,
    vendor_views,
    vendor_write_views,
    views,
)

app_name = 'stores_vendor'

urlpatterns = [
    path('application/', onboarding_views.vendor_application, name='application'),
    path('application/add-shop/', onboarding_views.vendor_add_shop, name='add_shop'),
    path('application/terms/', onboarding_views.vendor_terms, name='application_terms'),
    path('draft-popup/dismiss/', vendor_views.dismiss_draft_popup, name='dismiss_draft_popup'),
    path('chooser/', vendor_views.shop_chooser, name='chooser'),
    path('', vendor_views.vendor_home, name='home'),
path('notifications/', vendor_views.vendor_notifications, name='notifications'),
    # The owner's own storefront, whatever the shop's status. No shop slug in the
    # URL: @vendor_scope has already resolved the caller's own shop, so there is
    # nothing to tamper with and the public /shops/<slug>/ routes are untouched.
    path('preview/', views.VendorShopPreviewView.as_view(), name='shop_preview'),
    # The owner's own lookbook and contact pages, same reasoning as the
    # storefront preview: the public versions refuse a shop that is not ACTIVE,
    # which is precisely the shop whose gallery and contact details its owner
    # wants to check before submitting for approval.
    path('preview/lookbook/', views.VendorShopLookbookPreviewView.as_view(), name='shop_lookbook_preview'),
    path('preview/contact/', views.VendorShopContactPreviewView.as_view(), name='shop_contact_preview'),
    # About is its own preview, for the same reason it is its own public page.
    path('preview/about/', views.VendorShopAboutPreviewView.as_view(), name='shop_about_preview'),
    path('products/', vendor_views.vendor_products, name='products'),
    path('products/new/', vendor_write_views.vendor_product_create, name='product_create'),
    path('products/bulk/', vendor_write_views.vendor_product_bulk_create, name='product_bulk_create'),
    path('products/<int:product_id>/edit/', vendor_write_views.vendor_product_edit, name='product_edit'),
    path('products/<int:product_id>/delete/', vendor_write_views.vendor_product_delete, name='product_delete'),
	# Pause / resume. Its own endpoint because the delete view deletes on any
	# POST - a Pause button pointed at it would delete the product.
	path('products/<int:product_id>/toggle/', vendor_write_views.vendor_product_toggle, name='product_toggle'),
    path('categories/', vendor_write_views.vendor_categories, name='categories'),
    path('categories/new/', vendor_write_views.vendor_category_create, name='category_create'),
    path('categories/bulk/', vendor_write_views.vendor_category_bulk_create, name='category_bulk_create'),
    path('categories/<int:category_id>/edit/', vendor_write_views.vendor_category_edit, name='category_edit'),
    path('categories/<int:category_id>/delete/', vendor_write_views.vendor_category_delete, name='category_delete'),
	# Pause / resume. Separate from delete because that view destroys the row on
	# any POST - a Pause button aimed at it would delete the category.
	path('categories/<int:category_id>/toggle/', vendor_write_views.vendor_category_toggle, name='category_toggle'),
    path('orders/', vendor_views.vendor_orders, name='orders'),
    # The same analytics screen the admin's per-shop report uses, pinned to the
    # vendor's own shop. No slug in the URL on purpose - the shop comes from
    # membership, so there is nothing to edit to reach another vendor's data.
    path('analytics/', vendor_views.vendor_analytics, name='analytics'),
    path('activity/', vendor_views.vendor_activity, name='activity'),
    path('orders/<int:order_id>/', vendor_views.vendor_order_detail, name='order_detail'),
    # Fulfilment chain. One step per route so a crafted POST cannot skip a
    # state: each view refuses any status it is not responsible for.
    path('orders/<int:order_id>/process/', vendor_views.vendor_process_order, name='order_process'),
    path('orders/<int:order_id>/ship/', vendor_views.vendor_ship_order, name='order_ship'),
    path('orders/<int:order_id>/deliver/', vendor_views.vendor_deliver_order, name='order_deliver'),
    # Who bought from this shop. Derived from the shop's own orders, never from
    # the user table - see the view for the rule it enforces.
    path('customers/', vendor_views.vendor_customers, name='customers'),
    path('payments/', vendor_views.vendor_payments, name='payments'),
	# "What you are owed" is a different question from what Paystack moved, so it
	# keeps its own page rather than being folded into the transactions screen.
	path('payments/ledger/', vendor_views.vendor_payments_ledger, name='payments_ledger'),
    path('payments/adjustments/', communication_views.vendor_adjustments, name='adjustments'),
    path('messages/', communication_views.vendor_conversations, name='messages'),
    path('messages/heartbeat/', communication_views.vendor_chat_heartbeat, name='chat_heartbeat'),
    path('messages/new/', communication_views.vendor_new_conversation, name='message_new'),
    path('messages/<int:conversation_id>/', communication_views.vendor_conversation, name='message'),
    path('messages/customer/<int:conversation_id>/', communication_views.vendor_customer_conversation, name='customer_message'),
    path('content/', vendor_write_views.vendor_content, name='content'),
    path('visibility/', vendor_write_views.vendor_catalog_visibility, name='visibility'),
    # Payout approval. The three fields the vendor fills in, the live tick that
    # says Paystack accepted them, and the save that refuses anything unverified.
    path('payout/', vendor_payout_views.payout, name='payout'),
    path('payout/banks/', vendor_payout_views.payout_banks, name='payout_banks'),
    path('payout/verify/', vendor_payout_views.payout_verify, name='payout_verify'),
    path('payout/save/', vendor_payout_views.payout_save, name='payout_save'),
    # The vendor's own "I am ready for approval". Needed because approving now
    # requires a submitted shop.
    path('payout/submit/', vendor_payout_views.payout_submit, name='payout_submit'),
    # Where a vendor sets their shop's base location, base price, distance
    # bands and shop colour. The one place a seller controls what a customer
    # pays for delivery, and it is scoped to their own shop by @vendor_scope.
    path('delivery/', vendor_views.vendor_delivery_settings, name='delivery_settings'),
    # The hub those settings are reached through. Shop details, shop colour
    # and delivery settings in one place, because that is what a vendor means
    # by "my shop's content". Note the path: 'content/' is already the shop
    # details form, and a second route on the same path would be shadowed by it.
    path('content-management/', vendor_views.vendor_content_management, name='content_management'),
	]
