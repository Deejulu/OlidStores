"""Curated platform-management answers for admins using Admin mode."""

from core.chat_faq_matching import ChatFAQ as AdminFAQ
from core.chat_faq_matching import answer_faq
from django.urls import reverse


ADMIN_FAQS = (
	AdminFAQ(
		'What can I do in Admin mode?',
		(
			'admin mode help', 'admin dashboard functions', 'admin tools',
			'what can i manage as an admin', 'what is available to an administrator',
		),
		'Admin mode helps you manage platform orders, shops, products, customers, '
		'payments, analytics, delivery settings, content, and support conversations. '
		'Open the [Admin Dashboard](/admin-dashboard/) to choose a section.',
	),
	AdminFAQ(
		'Where do I review vendor shops?',
		('review vendor applications', 'approve a vendor shop', 'manage all shops'),
		'Review platform shops and their current status in '
		f'[Shop Management]({reverse("admin_dashboard:management_center")}).',
	),
	AdminFAQ(
		'Where do I manage platform orders?',
		('manage platform orders', 'review all orders', 'admin orders page'),
		f'Review platform orders in [Admin Orders]({reverse("admin_dashboard:order_list")}) '
		f'or focus on [Pending Orders]({reverse("admin_dashboard:pending_orders")}) awaiting action.',
	),
	AdminFAQ(
		'Where do I manage products and categories?',
		('manage platform products', 'admin product list', 'admin categories'),
		f'Use [Admin Products]({reverse("admin_dashboard:product_list")}) and '
		f'[Admin Categories]({reverse("admin_dashboard:category_list")}) '
		'for platform catalogue management.',
	),
	AdminFAQ(
		'Where do I manage customer accounts?',
		('admin customer accounts', 'manage platform customers', 'customer administration'),
		f'Open [Admin Customers]({reverse("admin_dashboard:customer_list")}) to review customer accounts.',
	),
	AdminFAQ(
		'Where can I review payment activity?',
		('admin payment activity', 'platform payment records', 'admin payments'),
		f'Review platform payment records in [Admin Payments]({reverse("admin_dashboard:payments_dashboard")}).',
	),
	AdminFAQ(
		'Where do I review support conversations?',
		('admin support inbox', 'open the chat inbox', 'review customer chats'),
		f'Open the [Admin Chat Inbox]({reverse("admin_dashboard:chat_list")}) '
		'to review and respond to support conversations.',
	),
	AdminFAQ(
		'Where do I update platform content?',
		('manage platform content', 'edit site content', 'admin content management'),
		f'Use [Content Management]({reverse("admin_dashboard:content_manage")}) to manage platform content.',
	),
	AdminFAQ(
		'Where do I view platform analytics?',
		('admin analytics dashboard', 'platform analytics', 'view shop analytics'),
		f'Open [Admin Analytics]({reverse("admin_dashboard:analytics_dashboard")}) '
		'to review platform and shop analytics.',
	),
	AdminFAQ(
		'Where do I manage delivery settings?',
		('admin delivery settings', 'platform delivery pricing', 'manage delivery zones'),
		f'Open [Delivery Settings]({reverse("admin_dashboard:delivery_pricing")}) '
		'to review platform delivery pricing and coverage.',
	),
)


def answer_admin_faq(message):
	return answer_faq(message, ADMIN_FAQS)
