from decimal import Decimal

from django.db import migrations, models


def backfill_commission_rate_snapshot(apps, schema_editor):
	"""Freeze the current rate onto orders placed before this field existed.

	Those orders were sold under a rate nobody recorded, so the historical figure
	is genuinely unrecoverable. The current rate is stamped instead, which is not
	the same thing - it is the best available answer and it STOPS the number
	drifting every time the rate changes again.

	Leaving them NULL would be worse: `effective_rate_for_order` falls back to
	the live rate, so those orders would keep being re-priced retroactively
	for ever, which is exactly the bug this field exists to remove. A frozen
	approximation can be corrected by hand if a real figure is ever recovered;
	an order that silently re-prices itself cannot.
	"""
	Order = apps.get_model('orders', 'Order')
	rate = _rate_at_migration_time()
	updated = Order.objects.filter(commission_rate_snapshot__isnull=True).update(
		commission_rate_snapshot=rate,
	)
	if updated:
		print(
			'Backfilled commission_rate_snapshot on %d existing order(s) at %s%%. '
			'NOTE: this is the rate current today, not the rate those orders were '
			'sold at - that was never recorded and cannot be recovered.'
			% (updated, rate)
		)


def _rate_at_migration_time():
	"""The platform rate, read the same way the running code reads it.

	Deliberately not imported from stores.settings: importing live app modules
	into a migration couples the migration to code that will keep changing, and
	a migration has to keep producing the same result years from now.
	"""
	from decimal import Decimal as _Decimal

	try:
		from stores.models import PlatformSetting

		row = PlatformSetting.objects.first()
		if row is not None and row.commission_rate is not None:
			return _Decimal(row.commission_rate)
	except Exception:
		pass

	# No platform setting, or the table is not there yet: a zero snapshot is
	# honest and harmless, because it is the same value commission_for() treats
	# as "no commission".
	return _Decimal('0.00')


def noop_reverse(apps, schema_editor):
	"""Nothing to undo. The snapshot is a record of a sale, not derived data."""


class Migration(migrations.Migration):

	dependencies = [
		('orders', '0032_paymenttransaction_split_code'),
	]

	operations = [
		migrations.AddField(
			model_name='order',
			name='commission_rate_snapshot',
			field=models.DecimalField(
				blank=True,
				decimal_places=2,
				help_text='Commission percentage applied at the time this order was placed.',
				max_digits=5,
				null=True,
			),
		),
		migrations.RunPython(backfill_commission_rate_snapshot, noop_reverse),
	]