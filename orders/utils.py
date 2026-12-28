import logging
from decimal import Decimal

import requests
from django.conf import settings

from stores.utils import get_default_store

logger = logging.getLogger(__name__)


def verify_paystack_reference(reference):
    """Verify a Paystack transaction reference with Paystack API and return the parsed JSON or None on error."""
    if not reference:
        return None
    headers = {"Authorization": f"Bearer {settings.PAYSTACK_SECRET}"}
    try:
        resp = requests.get(f"https://api.paystack.co/transaction/verify/{reference}", headers=headers, timeout=10)
        if resp.status_code != 200:
            logger.error("Paystack verify returned HTTP %s for reference %s: %s", resp.status_code, reference, resp.text[:500])
            return None
        return resp.json()
    except requests.exceptions.Timeout:
        logger.error("Paystack verify timed out for reference %s", reference)
        return None
    except requests.exceptions.ConnectionError as e:
        logger.error("Paystack verify connection error for reference %s: %s", reference, e)
        return None
    except Exception as e:
        logger.exception("Paystack verify unexpected error for reference %s: %s", reference, e)
        return None


def process_paystack_webhook(payload):
    """Process a Paystack webhook payload dict.
    Returns (ok:bool, message:str)
    
    This function automatically:
    1. Creates/updates PaymentTransaction records
    2. Finds the associated Order (if exists) via metadata or creates one
    3. Updates order status to 'Processing' when payment succeeds
    """
    try:
        event = payload.get('event')
        data = payload.get('data', {})
        
        if event != 'charge.success':
            return (False, 'unsupported event')
        
        reference = data.get('reference')
        if not reference:
            return (False, 'missing reference')

        from django.db import transaction
        from .models import PaymentTransaction, Order, OrderGroup

        # Fast-path idempotency check before making the network call.
        existing = PaymentTransaction.objects.filter(reference=reference).first()
        if existing and existing.order_group:
            group_orders = existing.order_group.orders.all()
            if group_orders.exists() and all(o.status != 'Pending' for o in group_orders):
                return (True, 'already processed')
        elif existing and existing.order and existing.order.status != 'Pending':
            return (True, 'already processed')

        # Verify via Paystack API outside any DB lock.
        resp = verify_paystack_reference(reference)
        if not resp or not resp.get('status'):
            return (False, 'verify failed')

        txdata = resp.get('data', {})
        amount_kobo = int(txdata.get('amount', 0))
        amount_value = (Decimal(amount_kobo) / Decimal('100')).quantize(Decimal('0.01'))

        # Extract payment method from Paystack response
        payment_method = txdata.get('channel', '')
        if not payment_method and 'authorization' in txdata:
            payment_method = txdata['authorization'].get('channel', '')

        emails_to_send = []
        with transaction.atomic():
            # Lock the existing PaymentTransaction row so concurrent webhooks
            # cannot double-process the same reference.
            existing = (
                PaymentTransaction.objects.select_for_update()
                .filter(reference=reference)
                .first()
            )
            if existing and existing.order_group:
                group_orders = list(existing.order_group.orders.select_for_update().all())
                if group_orders and all(o.status != 'Pending' for o in group_orders):
                    return (True, 'already processed')
                orders = group_orders
                order = orders[0] if orders else None
            elif existing and existing.order:
                order = Order.objects.select_for_update().filter(pk=existing.order_id).first()
                if order and order.status != 'Pending':
                    return (True, 'already processed')
                orders = [order] if order else []
            else:
                order = None
                orders = []
                # No existing transaction for this reference — transaction will be saved
                # without an order link and can be reconciled manually in the admin.
                logger.warning(
                    'Paystack webhook: no order found for reference %s (amount=%s). '
                    'PaymentTransaction saved without order link for manual reconciliation.',
                    reference, amount_value
                )

            # Create or update PaymentTransaction
            payment_store = order.store if order else get_default_store()
            if existing:
                existing.status = txdata.get('status', existing.status)
                existing.amount = amount_value
                existing.currency = txdata.get('currency', existing.currency)
                existing.payment_method = payment_method
                existing.raw_response = txdata
                if order:
                    existing.order = order
                    existing.store = order.store
                existing.save()
                pt = existing
            else:
                pt = PaymentTransaction.objects.create(
                    reference=reference,
                    store=payment_store,
                    order=order,
                    amount=amount_value,
                    currency=txdata.get('currency', 'NGN'),
                    status=txdata.get('status', ''),
                    payment_method=payment_method,
                    raw_response=txdata
                )

            # AUTO-UPDATE ORDER STATUS when payment succeeds.
            if orders and txdata.get('status') == 'success':
                webhook_currency = (txdata.get('currency') or 'NGN').upper()
                if webhook_currency != 'NGN':
                    logger.warning(
                        'Paystack webhook: order group charged in %s, not NGN. Not '
                        'advancing status.', webhook_currency
                    )
                    return (False, f'order group was charged in {webhook_currency}, not NGN')

                expected_value = sum(
                    (o.total + (o.delivery_fee or Decimal('0.00')) for o in orders),
                    Decimal('0.00'),
                )
                if abs(amount_value - expected_value) > Decimal('0.01'):
                    logger.warning(
                        'Paystack webhook: order group expected %s but Paystack '
                        'confirmed %s. Not advancing status.',
                        expected_value, amount_value
                    )
                    return (
                        False,
                        f'order group amount mismatch: expected {expected_value}, '
                        f'charged {amount_value}',
                    )

                # Update all orders in the group to Processing (payment confirmed)
                pending_orders = [o for o in orders if o.status == 'Pending']
                if pending_orders:
                    for o in pending_orders:
                        o.status = 'Processing'
                        o.save()
                        emails_to_send.append(o)

                    # Send confirmation emails & clear cache only after commit
                    def _after_commit():
                        for ord_obj in emails_to_send:
                            _send_order_confirmation_email(ord_obj)
                        from django.core.cache import cache
                        cache.delete('order_tab_counts')

                    transaction.on_commit(_after_commit)
                    return (True, f'payment confirmed, {len(pending_orders)} order(s) updated to Processing')
                else:
                    return (True, 'payment confirmed, order group already processed')
            elif orders:
                return (True, f'transaction created/updated for {len(orders)} order(s)')
            else:
                return (True, 'transaction created without order link')

    except Exception as e:
        logger.exception('Paystack webhook processing error')
        return (False, f'webhook error: {type(e).__name__}: {str(e)[:200]}')


def stock_was_reserved(order):
    """Whether this order ever had stock taken for it.

    `place_order_group` writes a `stock_reduction` marker when it reserves
    stock. Restoring stock for an order with no marker means restoring stock
    that was never taken, which inflates inventory. Orders created outside the
    service - by the admin, by sample data, by the legacy paths - have no
    marker, so their stock was never reserved and must not be given back.
    """
    from .models import OrderAuditLog

    return OrderAuditLog.objects.filter(order=order, action='stock_reduction').exists()


def reverse_order_stock(order):
    """
    Reverse stock for all items in an order.
    Used when orders are cancelled or deleted.

    Restores exactly the unit that was reserved: the variant when the line has
    one, otherwise the product. Adding back to BOTH was a real inventory bug -
    a variant order never decremented the parent product, so cancelling it
    inflated the product's count by the sold quantity on every cancellation.

    Returns:
        dict: {
            'success': bool,
            'message': str,
            'reversed_items': [{'product_id': id, 'variant_id': id, 'quantity': qty}, ...]
        }
    """
    from django.db import transaction
    from .models import OrderAuditLog
    from products.models import Product, ProductVariant

    # Guard against double-reversal
    if OrderAuditLog.objects.filter(order=order, action='stock_reversal').exists():
        return {
            'success': True,
            'message': 'Stock already reversed for this order',
            'reversed_items': []
        }

    # Nothing was reserved, so nothing is given back.
    if not stock_was_reserved(order):
        return {
            'success': True,
            'message': 'No stock was reserved for this order, so none was restored',
            'reversed_items': [],
            'skipped': 'no_reservation_marker',
        }

    try:
        with transaction.atomic():
            reversed_items = []

            # Get all items for this order
            items = order.items.all()

            # Lock in a stable order. Two concurrent cancellations touching the
            # same products in opposite cart order would otherwise deadlock.
            items = sorted(
                items,
                key=lambda i: (i.variant_id if i.variant_id else 0, i.product_id),
            )

            for item in items:
                # Restore exactly one unit of stock, matching what
                # _reserve_stock took: the variant if the line has one,
                # otherwise the parent product.
                if item.variant:
                    variant = ProductVariant.objects.select_for_update().get(id=item.variant.id)
                    variant.stock += item.quantity
                    variant.save(update_fields=['stock'])

                    reversed_items.append({
                        'variant_id': item.variant.id,
                        'variant_name': str(item.variant),
                        'product_id': item.product_id,
                        'quantity': item.quantity,
                        'type': 'ProductVariant'
                    })
                elif item.product:
                    product = Product.objects.select_for_update().get(id=item.product.id)
                    product.stock += item.quantity
                    product.save(update_fields=['stock', 'updated_at'])

                    reversed_items.append({
                        'product_id': item.product.id,
                        'product_name': item.product.name,
                        'quantity': item.quantity,
                        'type': 'Product'
                    })
            
            # Log the reversal in OrderAuditLog
            if reversed_items:
                OrderAuditLog.objects.create(
                    order=order,
                    action='stock_reversal',
                    stock_reversed={
                        'items': reversed_items,
                        'total_items': len(items)
                    }
                )
            
            return {
                'success': True,
                'message': f'Successfully reversed stock for {len(items)} items',
                'reversed_items': reversed_items
            }
            
    except Exception as e:
        logger.exception(f"Error reversing stock for order {order.id}: {str(e)}")
        return {
            'success': False,
            'message': f'Error reversing stock: {str(e)}',
            'reversed_items': []
        }


def _send_order_confirmation_email(order):
	"""Send branded HTML order confirmation email."""
	try:
		from django.core.mail import EmailMultiAlternatives
		from django.conf import settings
		from django.template.loader import render_to_string
		from django.http import HttpRequest

		if not order.email:
			return

		# Build a fake request for template context
		request = HttpRequest()
		request.META['HTTP_HOST'] = settings.ALLOWED_HOSTS[0] if settings.ALLOWED_HOSTS else 'localhost'

		context = {
			'order': order,
			'subject': f'Payment Confirmed - Order #{order.id}',
			'site_name': getattr(settings, 'SITE_NAME', 'Olid Stores'),
			'footer_text': '',
			'request': request,
		}

		html_content = render_to_string('emails/payment_confirmed.html', context)
		text_content = f"Your payment for Order #{order.id} has been confirmed. Your order is now being processed."

		msg = EmailMultiAlternatives(
			subject=f'Payment Confirmed - Order #{order.id}',
			body=text_content,
			from_email=settings.DEFAULT_FROM_EMAIL,
			to=[order.email],
		)
		msg.attach_alternative(html_content, "text/html")
		msg.send(fail_silently=True)
	except Exception:
		import logging
		logger = logging.getLogger(__name__)
		logger.exception(f"Failed to send order confirmation email for order {order.id}")


def send_order_shipped_email(order):
	"""Send branded HTML order shipped notification."""
	try:
		from django.core.mail import EmailMultiAlternatives
		from django.conf import settings
		from django.template.loader import render_to_string
		from django.http import HttpRequest

		if not order.email:
			return

		request = HttpRequest()
		request.META['HTTP_HOST'] = settings.ALLOWED_HOSTS[0] if settings.ALLOWED_HOSTS else 'localhost'

		context = {
			'order': order,
			'subject': f'Order Shipped - Order #{order.id}',
			'site_name': getattr(settings, 'SITE_NAME', 'Olid Stores'),
			'footer_text': '',
			'request': request,
		}

		html_content = render_to_string('emails/order_shipped.html', context)
		text_content = f"Your order #{order.id} has been shipped and is on its way!"

		msg = EmailMultiAlternatives(
			subject=f'Order Shipped - Order #{order.id}',
			body=text_content,
			from_email=settings.DEFAULT_FROM_EMAIL,
			to=[order.email],
		)
		msg.attach_alternative(html_content, "text/html")
		msg.send(fail_silently=True)
	except Exception:
		import logging
		logger = logging.getLogger(__name__)
		logger.exception(f"Failed to send order shipped email for order {order.id}")

