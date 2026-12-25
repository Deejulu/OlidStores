
from django.urls import path
from .views import test_users, UserLoginView, UserLogoutView, profile, profile_edit, customer_dashboard, order_history, wishlist_view, wishlist_add_view, wishlist_remove_view, activity_view, notifications_view, mark_notification_read, mark_all_notifications_read, feedback_view, CustomPasswordChangeView, addresses_view, address_edit_view, address_delete_view, chat_history, chat_conversation_detail, resolve_bank_account
from .signup_existing import signup_existing
from .views_verification import (
    signup as security_question_signup, credentials_download, credentials_download_file,
    account_recovery, recovery_success, set_new_password, email_recovery, verify_recovery_email, resend_recovery_email
)
from django.shortcuts import render

# The customer-initiated order cancellation endpoint. Imported here rather than
# defined in users/ because the rule it enforces lives with the other order
# status rules in the stores app.
from stores.customer_views import cancel_order as stores_cancel_order

app_name = 'users'

urlpatterns = [
	path('notifications/', notifications_view, name='notifications'),
	path('notifications/read/<int:pk>/', mark_notification_read, name='notification_mark_read'),
	path('notifications/read-all/', mark_all_notifications_read, name='mark_all_notifications_read'),
	path('test/', test_users, name='users_test'),
	path('chat/', chat_history, name='chat_history'),
	path('chat/<int:conv_id>/', chat_conversation_detail, name='chat_conversation'),
	path('login/', UserLoginView.as_view(), name='login'),
	path('logout/', UserLogoutView.as_view(), name='logout'),
	
	# Registration is three security questions, no email OTP. This is the
	# security-question signup from views_verification, imported under an
	# explicit name: it previously shadowed the `signup` from .views, so which
	# one served /signup/ depended on import order rather than intent.
	path('signup/', security_question_signup, name='signup'),
	path('signup/existing/', signup_existing, name='signup_existing'),
	
	# Credentials download
	path('signup/credentials/', credentials_download, name='credentials_download'),
	path('signup/credentials/download/', credentials_download_file, name='credentials_download_file'),
	
	path('profile/', profile, name='profile'),
	path('profile/edit/', profile_edit, name='profile_edit'),
	path('dashboard/', customer_dashboard, name='dashboard'),
	path('orders/', order_history, name='order_history'),
	# Customer-initiated cancellation of their own order. The view lives in the
	# stores app because the cancellability rule belongs with the other
	# order-status rules; the route is here because this is the account area the
	# returns policy tells customers to use.
	path('orders/<int:order_id>/cancel/', stores_cancel_order, name='order_cancel'),
	path('activity/', activity_view, name='activity'),
	path('help/', lambda request: render(request, 'users/help.html'), name='help'),
	path('feedback/', feedback_view, name='feedback'),
	path('wishlist/', wishlist_view, name='wishlist'),
	path('wishlist/add/', wishlist_add_view, name='wishlist_add'),
	path('wishlist/remove/', wishlist_remove_view, name='wishlist_remove'),
	path('password/change/', CustomPasswordChangeView.as_view(), name='password_change'),
	path('addresses/', addresses_view, name='addresses'),
	path('addresses/edit/<int:pk>/', address_edit_view, name='address_edit'),
	path('addresses/delete/<int:pk>/', address_delete_view, name='address_delete'),
	
	# Password Reset - Security Questions Only (no email)
	path('password-reset/', account_recovery, name='password_reset'),
	path('recovery/', account_recovery, name='account_recovery'),
	path('set-new-password/', set_new_password, name='set_new_password'),
	path('resolve-bank-account/', resolve_bank_account, name='resolve_bank_account'),
	path('recovery/success/', recovery_success, name='recovery_success'),
path('email-recovery/<str:username>/', email_recovery, name='email_recovery'),
path('verify-recovery-email/', verify_recovery_email, name='verify_recovery_email'),
path('resend-recovery-email/<str:username>/', resend_recovery_email, name='resend_recovery_email'),
]
