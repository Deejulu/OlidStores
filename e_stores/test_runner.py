"""Test runner that keeps the loose diagnostic scripts out of the suite.

The repository root holds a few one-off diagnostic scripts whose names match
Django's ``test*.py`` discovery pattern: ``test_full_otp_flow.py``,
``test_new_features.py`` and ``test_paystack_keys.py``. Each one runs its
scenario at import time - creating users, deleting rows and opening a real SMTP
connection - so a plain discovery pass imports them, reports three
``unittest.loader._FailedTest`` errors that are not test failures at all, and
burns one SMTP connect timeout per script.

Those scripts are still runnable by hand. This only stops the suite from
importing them.

Discovery is therefore scoped to the project's own apps plus the standalone
``scoping_lint`` package, instead of the project root.
"""

from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.test.runner import DiscoverRunner

# Packages at the project root that hold real tests but are not in INSTALLED_APPS.
EXTRA_TEST_PACKAGES = ('scoping_lint',)


class AppTestRunner(DiscoverRunner):
	"""DiscoverRunner that ignores the project root's loose ``test_*.py`` scripts."""

	def _default_labels(self):
		base = settings.BASE_DIR.resolve()
		labels = []
		# Iterate the resolved app configs rather than INSTALLED_APPS: entries
		# like 'stores.apps.StoresConfig' name a config class, not an importable
		# package, so importing the raw string finds no __path__.
		for config in apps.get_app_configs():
			app_dir = Path(config.path).resolve()
			if base in app_dir.parents:
				labels.append(config.name)
		labels.extend(EXTRA_TEST_PACKAGES)
		return labels

	def build_suite(self, test_labels=None, **kwargs):
		if not test_labels:
			test_labels = self._default_labels()
		return super().build_suite(test_labels, **kwargs)