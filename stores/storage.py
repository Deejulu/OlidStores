"""Private file storage for documents that must not be publicly addressable.

Vendor identity documents backing bank details cannot live on ordinary media.
Product images and payment receipts are public by design; a vendor's bank
statement or ID document is not, and a media URL that merely is unguessable is
still public to anyone who obtains it.

Files here are stored under MEDIA_ROOT but are served ONLY through
stores.views.kyc_document_view, which checks the caller. That keeps the
deployment story simple - no signed-URL machinery, no second storage backend to
operate - while making the files unreachable without authorisation.
"""

import os

from django.conf import settings
from django.core.files.storage import FileSystemStorage


class KYCStorage(FileSystemStorage):
	"""Filesystem storage whose files are served only by an authorised view."""

	def __init__(self, *args, **kwargs):
		kwargs.setdefault('location', os.path.join(settings.MEDIA_ROOT, 'private'))
		kwargs.setdefault('file_permissions_mode', 0o640)
		super().__init__(*args, **kwargs)

	def url(self, name):
		# A deliberate refusal rather than a working public URL. Reaching a KYC
		# document must go through the serving view, which authorises.
		raise ValueError(
			'KYC documents are not publicly addressable. Serve them through '
			'stores.views.kyc_document_view, which checks the caller.'
		)


private_document_storage = KYCStorage()