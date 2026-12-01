from django.urls import path


from .views import (
    test_admin_dashboard, dashboard_home, management_center, inventory_management, personal_shop, admin_profile,
    product_list, product_create, product_edit, product_delete, product_toggle, product_bulk_create,
    category_list, category_create, category_edit, category_delete, category_toggle, category_populate_sample, category_remove_sample,
    order_list, order_list_ajax, order_detail,
    customer_list, customer_detail, add_customer, verify_customer_otp, admin_credentials, admin_credentials_download,
    analytics_dashboard, generate_sample_data, send_analytics_report, compute_daily_metrics_view,
    vendor_analytics_general, vendor_analytics_personal,
    content_manage,
    feedback_list, notification_list, mark_all_notifications_read,
vendor_notifications_overview, admin_vendor_notifications_detail,
    admin_notification_mark_read, admin_chat_mark_read, admin_feedback_resolve,
    pending_orders_view, payments_dashboard_view, payment_detail_view, payment_print_slip,
    chat_conversation_list, chat_conversation_detail, chat_admin_poll,
    auto_reply_manage, populate_sample_data_full, delete_sample_data_full, sample_task_status,
    admin_role_required,
)

from delivery.views import (
    delivery_pricing, delivery_zones, delivery_locations, delivery_cities,
	delivery_locations_review,
)
from delivery.cms_views import cms_delivery_settings


app_name = 'admin_dashboard'

urlpatterns = [
    path('test/', test_admin_dashboard, name='admin_dashboard_test'),
    path('', dashboard_home, name='dashboard_home'),
    # The two halves of the dashboard. The chooser above names them; each is a
    # page of its own so "manage every shop" and "my own shop" cannot be read
    # as one list of fifteen links.
    path('management/', management_center, name='management_center'),
    path('inventory/', inventory_management, name='inventory_management'),
    path('my-shop/', personal_shop, name='personal_shop'),
    path('profile/', admin_profile, name='admin_profile'),
    # Delivery pricing
    path('delivery/', admin_role_required(delivery_pricing), name='delivery_pricing'),
    path('delivery/zones/', admin_role_required(delivery_zones), name='delivery_zones'),
    path('delivery/locations/', admin_role_required(delivery_locations), name='delivery_locations'),
    path('delivery/cities/', admin_role_required(delivery_cities), name='delivery_cities'),
    path('delivery/review/', admin_role_required(delivery_locations_review), name='delivery_locations_review'),
    path('delivery/cms-settings/', admin_role_required(cms_delivery_settings), name='cms_delivery_settings'),
    # Unified Sample Data
    path('sample-data/populate/', populate_sample_data_full, name='populate_sample_data_full'),
    path('sample-data/delete/', delete_sample_data_full, name='delete_sample_data_full'),
    path('sample-data/status/<str:task_name>/', sample_task_status, name='sample_task_status'),
    # Products
    path('products/', product_list, name='product_list'),
    path('products/add/', product_create, name='product_create'),
    path('products/bulk-add/', product_bulk_create, name='product_bulk_create'),
    path('products/<int:pk>/edit/', product_edit, name='product_edit'),
    path('products/<int:pk>/delete/', product_delete, name='product_delete'),
    path('products/<int:pk>/toggle/', product_toggle, name='product_toggle'),
    # Categories
    path('categories/', category_list, name='category_list'),
    path('categories/add/', category_create, name='category_create'),
    path('categories/<int:pk>/edit/', category_edit, name='category_edit'),
    path('categories/<int:pk>/delete/', category_delete, name='category_delete'),
    path('categories/<int:pk>/toggle/', category_toggle, name='category_toggle'),
    path('categories/populate-sample/', category_populate_sample, name='category_populate_sample'),
    path('categories/remove-sample/', category_remove_sample, name='category_remove_sample'),
    # Orders
    path('orders/', order_list, name='order_list'),
    path('orders/ajax/', order_list_ajax, name='order_list_ajax'),
    path('orders/<int:pk>/', order_detail, name='order_detail'),
    path('orders/pending/', pending_orders_view, name='pending_orders'),
    # Payments
    path('payments/', payments_dashboard_view, name='payments_dashboard'),
    path('payments/<str:reference>/', payment_detail_view, name='payment_detail'),
    path('payments/<str:reference>/print/', payment_print_slip, name='payment_print_slip'),
    # Customers
    path('customers/', customer_list, name='customer_list'),
    path('customers/add/', add_customer, name='add_customer'),
    path('customers/credentials/', admin_credentials, name='admin_credentials'),
    path('customers/credentials/download/', admin_credentials_download, name='admin_credentials_download'),
    path('customers/verify-otp/', verify_customer_otp, name='verify_customer_otp'),
    path('customers/<int:pk>/', customer_detail, name='customer_detail'),
    # Analytics
    path('analytics/', analytics_dashboard, name='analytics_dashboard'),
    # These two MUST stay above the <slug:store_slug> route below. Django
    # matches in order, so 'analytics/vendors/' would otherwise be read as
    # store_slug='vendors' and 404 on get_object_or_404. The existing
    # generate-sample/send-report/recompute routes have that same shadowing
    # bug today; moving them above the slug route is a separate fix.
    path('analytics/vendors/general/', vendor_analytics_general, name='vendor_analytics_general'),
    path('analytics/vendors/personal/', vendor_analytics_personal, name='vendor_analytics_personal'),
    path('analytics/<slug:store_slug>/', analytics_dashboard, name='analytics_store'),
    path('analytics/generate-sample/', generate_sample_data, name='generate_sample_data'),
    path('analytics/send-report/', send_analytics_report, name='send_analytics_report'),
    path('analytics/recompute/', compute_daily_metrics_view, name='compute_daily_metrics'),
    # Site Content Management
    path('content/', content_manage, name='content_manage'),
    path('feedback/', feedback_list, name='feedback_list'),
    path('notifications-admin/', notification_list, name='notification_list'),
path('notifications/vendors/', vendor_notifications_overview, name='vendor_notifications_overview'),
path('notifications/vendors/<int:pk>/', admin_vendor_notifications_detail, name='admin_vendor_notifications_detail'),
    path('notifications/clear-all/', mark_all_notifications_read, name='mark_all_notifications_read'),
    path('notifications/<int:pk>/mark-read/', admin_notification_mark_read, name='admin_notification_mark_read'),
    path('notifications/chat/<int:pk>/mark-read/', admin_chat_mark_read, name='admin_chat_mark_read'),
    path('notifications/feedback/<int:pk>/resolve/', admin_feedback_resolve, name='admin_feedback_resolve'),
    # Live Chat
    path('chat/', chat_conversation_list, name='chat_list'),
    path('chat/<int:pk>/', chat_conversation_detail, name='chat_detail'),
    path('chat/<int:pk>/poll/', chat_admin_poll, name='chat_poll'),
    path('chat/auto-replies/', auto_reply_manage, name='auto_reply_manage'),
]
