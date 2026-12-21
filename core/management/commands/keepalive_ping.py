import os
import time

import requests
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Ping the site keepalive endpoint every 13 minutes."

    def add_arguments(self, parser):
        parser.add_argument(
            "--url",
            default=os.getenv("KEEPALIVE_URL") or os.getenv("SITE_URL"),
            help="URL to ping (defaults to KEEPALIVE_URL or SITE_URL).",
        )
        parser.add_argument(
            "--interval",
            type=int,
            default=13 * 60,
            help="Seconds between pings (default: 780 = 13 minutes).",
        )
        parser.add_argument(
            "--loop",
            action="store_true",
            help="Keep pinging forever instead of pinging once.",
        )

    def handle(self, *args, **options):
        url = options["url"]
        if not url:
            self.stderr.write("Set KEEPALIVE_URL or SITE_URL, or pass --url.")
            return

        interval = options["interval"]
        while True:
            try:
                response = requests.get(url, timeout=10)
                self.stdout.write(
                    f"{time.strftime('%Y-%m-%d %H:%M:%S')} {url} -> {response.status_code}"
                )
            except Exception as exc:
                self.stderr.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} ping failed: {exc}")

            if not options["loop"]:
                return

            time.sleep(interval)