from django.urls import path

from . import admin_views, activity_views, communication_views

app_name = 'stores_admin'

admin_patterns = [
	path('admin/', admin_views.platform_overview, name='admin_overview'),
	path('admin/business-owners/', admin_views.business_owners, name='admin_business_owners'),
	path('admin/business-owners/<int:owner_id>/', admin_views.vendor_shops, name='admin_vendor_shops'),
	path('admin/payouts/', admin_views.payouts_dashboard, name='admin_payouts'),
	path('admin/stores/<slug:store_slug>/', admin_views.store_drilldown, name='admin_store'),
    path('admin/stores/<slug:store_slug>/delete/', admin_views.store_delete, name='admin_store_delete'),
    path('admin/stores/<slug:store_slug>/edit/', admin_views.store_edit, name='admin_store_edit'),
    path('admin/vendors/new/', admin_views.create_vendor, name='admin_create_vendor'),
	# One screen per kind of record. store_drilldown used to list all of these
	# at once, truncated by a hard slice, so a reader could not tell a capped
	# list from a complete one and could not reach past the cap. Detail routes
	# re-filter by shop rather than trusting the id in the URL.
	path('admin/stores/<slug:store_slug>/products/', admin_views.store_products, name='admin_store_products'),
	path('admin/stores/<slug:store_slug>/reviews/', admin_views.store_reviews, name='admin_store_reviews'),
	path('admin/stores/<slug:store_slug>/customers/', admin_views.store_customers, name='admin_store_customers'),
	path('admin/stores/<slug:store_slug>/customers/<int:user_id>/', admin_views.store_customer_detail, name='admin_store_customer'),
	path('admin/stores/<slug:store_slug>/orders/', admin_views.store_orders, name='admin_store_orders'),
	path('admin/stores/<slug:store_slug>/orders/<int:order_id>/', admin_views.store_order_detail, name='admin_store_order'),
	path('admin/stores/<slug:store_slug>/payments/', admin_views.store_payments, name='admin_store_payments'),
	path('admin/stores/<slug:store_slug>/payments/<str:reference>/', admin_views.store_payment_detail, name='admin_store_payment'),
	path('admin/stores/<slug:store_slug>/record-payout/', admin_views.store_record_payout, name='admin_record_payout'),
	path('admin/stores/<slug:store_slug>/payouts/', admin_views.store_payouts, name='admin_store_payouts'),
	path('admin/stores/<slug:store_slug>/activity/', admin_views.store_activity, name='admin_store_activity'),
	path('admin/stores/<slug:store_slug>/activity/<int:event_id>/', admin_views.store_activity_detail, name='admin_store_activity_detail'),
	path('admin/stores/<slug:store_slug>/status/', admin_views.store_status_change, name='admin_store_status'),
	path('admin/stores/<slug:store_slug>/view-as/', admin_views.view_as_vendor, name='admin_view_as'),
	path('admin/stores/<slug:store_slug>/setup-payout/', admin_views.store_setup_payout, name='admin_setup_payout'),
	path('admin/stores/<slug:store_slug>/commission/', admin_views.store_set_commission, name='admin_store_commission'),
	path('admin/stores/<slug:store_slug>/reset-payout/', admin_views.store_reset_payout, name='admin_reset_payout'),
	path('admin/commission/', admin_views.admin_commission_settings, name='admin_commission'),
path('admin/reconcile-payment/', admin_views.admin_reconcile_payment, name='admin_reconcile_payment'),
	path('admin/activity/', activity_views.platform_activity, name='admin_activity'),
	path('admin/adjustments/', communication_views.admin_adjustments, name='admin_adjustments'),
	path('admin/messages/', communication_views.admin_vendor_conversations, name='admin_vendor_messages'),
	# Opens (or creates) the admin's thread with one shop. Reachable for a shop
	# that has never written in, which is the case a thread list cannot reach.
	path('admin/messages/shop/<slug:store_slug>/', communication_views.admin_vendor_conversation_for_store, name='admin_vendor_message_for_store'),
	path('admin/messages/<int:conversation_id>/', communication_views.admin_vendor_conversation, name='admin_vendor_message'),
]

urlpatterns = admin_patterns
