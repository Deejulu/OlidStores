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
