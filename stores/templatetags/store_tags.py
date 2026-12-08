"""Template helpers for the tenant layer.

Only the one that has to exist: the order history pages are told by the returns
policy that a customer can cancel an order, so the button they are promised has
to be drawn from the same rule the endpoint enforces. A button that is drawn
when the view will refuse it is worse than no button, because the customer only
finds out after clicking.
"""

from django import template

register = template.Library()


@register.filter(name='cancellable')
def cancellable(order):
	"""True when this order can be cancelled right now.

	Delegates to stores.customer_views.customer_cancellable rather than
	repeating the status and payment rules, so the two cannot drift apart.
	"""
	from stores.customer_views import customer_cancellable

	allowed, _reason = customer_cancellable(order)
	return allowed


ACTION_LABELS = {
	'admin_viewed_store': ('Viewed shop overview', 'The platform opened this shop\'s overview page.'),
	'admin_viewed_store_activity': ('Viewed activity log', 'The platform read this shop\'s audit trail.'),
	'admin_viewed_store_activity_detail': ('Viewed activity event detail', 'The platform opened one event in the audit trail.'),
	'admin_viewed_store_payouts': ('Viewed payouts', 'The platform looked at this shop\'s payout records.'),
	'admin_viewed_store_products': ('Viewed products', 'The platform browsed this shop\'s product catalogue.'),
	'admin_viewed_store_reviews': ('Viewed reviews', 'The platform read customer reviews for this shop.'),
	'admin_viewed_store_customers': ('Viewed customers', 'The platform listed this shop\'s customers.'),
	'admin_viewed_store_customer': ('Viewed customer detail', 'The platform opened one customer record.'),
	'admin_viewed_store_orders': ('Viewed orders', 'The platform listed this shop\'s orders.'),
	'admin_viewed_store_order': ('Viewed order detail', 'The platform opened one order.'),
	'admin_viewed_store_payments': ('Viewed payments', 'The platform listed this shop\'s payments.'),
	'admin_viewed_store_payment': ('Viewed payment detail', 'The platform opened one payment.'),
	'admin_viewed_as_vendor': ('Opened shop as vendor (read-only)', 'The platform viewed the shop through the vendor dashboard, in read-only mode.'),
}


def _split(note):
	return ACTION_LABELS.get(note, (note, ''))


@register.filter(name='activity_action_label')
def activity_action_label(note):
	"""Human-readable label for a machine action note."""
	return _split(note)[0]


@register.filter(name='activity_action_detail')
def activity_action_detail(note):
	"""One-sentence explanation of what an action means."""
	return _split(note)[1]
