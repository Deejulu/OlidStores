"""Update stale delivery-time wording in the CMS-editable policy content.

The FAQ and Terms pages render SiteContent.content when it exists, which
overrides the template fallbacks. This brings that live copy in line with the
site-wide "1-5 days" window, after which David can still edit it freely
through Content Management.
"""

import re

from django.db import migrations

# Ordered (pattern, replacement) pairs applied to each policy row.
REPLACEMENTS = [
    (
        re.compile(
            r"^(\s*[-*]?\s*)Standard Delivery:\s*3-7 business days within Lagos\s*$",
            re.IGNORECASE | re.MULTILINE,
        ),
        r"\1Delivery: 1-5 days after dispatch",
    ),
    (
        re.compile(
            r"^(\s*[-*]?\s*)Nationwide Delivery:\s*5-14 business days depending on location\s*$",
            re.IGNORECASE | re.MULTILINE,
        ),
        r"\1Coverage: All 36 states and the Federal Capital Territory",
    ),
    (
        re.compile(
            r"^(\s*[-*]?\s*)Nationwide:\s*5-14 business days depending on your location\s*$",
            re.IGNORECASE | re.MULTILINE,
        ),
        r"\1We deliver to all 36 states and the Federal Capital Territory",
    ),
]

# Any surviving duration phrasing in a delivery context -> the single window.
LOOSE = [
    (re.compile(r"3-7 business days", re.IGNORECASE), "1-5 days"),
    (re.compile(r"5-14 business days", re.IGNORECASE), "1-5 days"),
    (re.compile(r"2-3 days within Lagos", re.IGNORECASE), "1-5 days"),
    (re.compile(r"5 days nationwide", re.IGNORECASE), "1-5 days"),
]


def update_delivery_copy(apps, schema_editor):
    SiteContent = apps.get_model("core", "SiteContent")
    for row in SiteContent.objects.filter(key__in=["faq", "terms", "shipping"]).all():
        content = row.content or ""
        if not content:
            continue
        original = content
        for pattern, replacement in REPLACEMENTS:
            content = pattern.sub(replacement, content)
        for pattern, replacement in LOOSE:
            content = pattern.sub(replacement, content)
        if content != original:
            row.content = content
            row.save(update_fields=["content", "updated_at"])


def revert_delivery_copy(apps, schema_editor):
    # Text restoration is not mechanical; left intentionally blank.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0032_alter_sitecontent_delivery_fee_24h_and_more"),
    ]

    operations = [
        migrations.RunPython(update_delivery_copy, revert_delivery_copy),
    ]
