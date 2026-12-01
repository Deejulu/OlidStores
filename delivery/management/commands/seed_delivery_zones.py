"""
Seed the delivery pricing system.

Normally unnecessary - the same data is seeded by migration
`delivery.0002_seed_default_delivery_data`, which runs on every install and
deploy. Use this command to re-apply the default State/LGA -> zone mapping
after a bulk change, or to set the base price from the command line.

Idempotent, and it never overwrites numbers you have edited in the admin.
"""
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from delivery.data_nigeria import NIGERIA_STATES
from delivery.models import (
    DeliveryLocation,
    DeliveryState,
    DeliveryPricingSettings,
    DeliverySizeRule,
    DeliveryZone,
    MajorCity,
)
from delivery.defaults import seed_all


class Command(BaseCommand):
    help = 'Seed delivery zones, size multipliers, base price and state/LGA mappings.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--force',
            action='store_true',
            help='Re-apply the default zone mapping to every location, '
                 'overwriting manual changes made in the admin.',
        )
        parser.add_argument(
            '--base-price',
            type=str,
            default=None,
            help='Set the base delivery price, e.g. 3000.00',
        )

    @transaction.atomic
    def handle(self, *args, **options):
        base_price = None
        if options['base_price']:
            base_price = Decimal(options['base_price'])

        stats = seed_all(
            DeliveryZone, DeliverySizeRule, DeliveryPricingSettings, DeliveryLocation,
            MajorCity=MajorCity, DeliveryState=DeliveryState,
            force=options['force'], base_price=base_price,
        )

        self.stdout.write('')
        for zone in DeliveryZone.objects.order_by('sort_order', 'id'):
            self.stdout.write(
                f"  zone {zone.code}: {zone.name} (x{zone.multiplier}) "
                f"[{'available' if zone.is_available else 'SWITCHED OFF'}]"
            )
        for rule in DeliverySizeRule.objects.order_by('sort_order', 'id'):
            self.stdout.write(f"  size {rule.size}: x{rule.multiplier}")
        self.stdout.write(f"  base price: N{stats['base_price']}")
        self.stdout.write(
            f"  major cities: {stats['cities_created']} created, "
            f"{MajorCity.objects.count()} total"
        )
        self.stdout.write('')
        self.stdout.write(
            f"  zones: {stats['zones_created']} created, {stats['zones_existing']} already existed"
        )
        self.stdout.write(
            f"  sizes: {stats['sizes_created']} created, {stats['sizes_existing']} already existed"
        )
        self.stdout.write(
            f"  locations: {stats['locations_created']} created, "
            f"{stats['locations_existing']} already existed, "
            f"{DeliveryLocation.objects.count()} total across {len(NIGERIA_STATES)} states + FCT"
        )
        if options['force']:
            self.stdout.write(f"  --force: {stats['remapped']} locations re-mapped to defaults")
        else:
            self.stdout.write('  Existing zone assignments left untouched (use --force to reset)')

        self.stdout.write(self.style.SUCCESS('Delivery pricing ready.'))
