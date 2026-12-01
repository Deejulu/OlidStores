"""Customer-side actions on a customer's own order.

Separate from the vendor panel and from the admin dashboard because the
audience differs: this is the only place a customer acts on an order, and the
only one where the actor is the person who paid.

The cancellation rule lives here rather than in a view body, because the
account page needs the same answer to decide whether to draw a Cancel button at
all. `customer_cancellable` is that single source; the template filter in
stores/templatetags/store_tags.py calls it, so the button and the endpoint can
never disagree about what is possible.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from orders.models import Order

# The returns policy, the help page and the chat replies all tell a customer to
# click Cancel Order, so the button appears only where the platform will honour
# it and an explanation is given where it will not.
CANCELLABLE_STATUSES = ('Pending', 'Processing')

CANCELLATION_REFUSED_REASONS = {
	'shipped': (
		'This order has already been shipped, so it cannot be cancelled here. '
		'Contact support to arrange a return.'
	),
	'cancelled': 'This order is already cancelled.',
	'paid': (
		'This order has a confirmed payment, so cancelling it needs a refund. '
		'Contact support with your order number and it will be handled for you.'
	),
	'other_shop': 'This order does not belong to your account.',
}


def customer_cancellable(order):
	"""Can this customer cancel this order right now, and if not, why.

	Returns (bool, reason). The reason is one of the keys in
	CANCELLATION_REFUSED_REASONS and is written to be shown to a customer, not
	to a developer.

	Two rules, both about money:

	  * Only before it ships. Once an order is Shipped the goods are gone, and
	    reversing the order's stock reservation would hand back units that this
	    order no longer holds.

	  * Never over a confirmed payment. Cancelling a paid order means refunding
	    it, which is not a button a customer can press on themselves. The admin
	    dashboard already refuses to cancel orders with a successful payment for
	    the same reason, and the two must agree.
	"""
	if order.status not in CANCELLABLE_STATUSES:
		if order.status in ('Shipped', 'Delivered'):
			return False, 'shipped'
		if order.status == 'Cancelled':
			return False, 'cancelled'
		return False, 'other_shop'

	if order.paymenttransaction_set.filter(status='success').exists():
		return False, 'paid'

	return True, ''


@login_required
@require_POST
def cancel_order(request, order_id):
	"""Cancel one of the caller's own orders.

	Stock is NOT touched here. The status change goes through order.save(), and
	the existing post_save signal on Order reverses the reservation through
	orders.utils.reverse_order_stock, which restores only the unit that was
	actually reserved - the variant when the line has one, otherwise the
	product - and refuses to run twice. Calling that helper directly as well
	would fight its own double-reversal guard, and reaching for the stock fields
	by hand is exactly the bug the helper was written to remove.
	"""
	order = get_object_or_404(
		Order.objects.select_related('store').prefetch_related('items'),
		id=order_id,
		user=request.user,
	)

	allowed, reason = customer_cancellable(order)
	if not allowed:
		if reason == 'other_shop':
			# Not the caller's order: 404 rather than a message, so the endpoint
			# does not confirm that somebody else's order id exists.
			return redirect('users:order_history')
		messages.error(request, CANCELLATION_REFUSED_REASONS[reason])
		return redirect('users:order_history')

	with transaction.atomic():
		# Re-read under a lock: two tabs open at once, or a vendor shipping the
		# order at the same moment, must not both pass the check above.
		locked = Order.objects.select_for_update().get(pk=order.pk)
		allowed, reason = customer_cancellable(locked)
		if not allowed:
			messages.error(
				request,
				CANCELLATION_REFUSED_REASONS.get(
					reason, 'This order can no longer be cancelled.',
				),
			)
			return redirect('users:order_history')

		# save(), not .update(), so the status-change signal runs: the customer
		# notification, and the stock reversal through the existing helper.
		locked.status = 'Cancelled'
		locked.save(update_fields=['status', 'updated_at'])

	messages.success(
		request,
		f'Order {locked.number} has been cancelled. Any stock it was holding '
		f'has been returned.',
	)
	return redirect('users:order_history')
