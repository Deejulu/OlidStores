"""
Middleware for account verification state.

There is deliberately NO redirect here any more.

This used to bounce customers whose `email_verified` was False to
`users:verify_existing_user` - a route that was never registered, so the
redirect raised NoReverseMatch and returned a 500. Its exempt and public URL
lists also referenced a `/users/...` prefix that no longer exists; account
routes are mounted under `/accounts/`, so nothing was exempt either.

Registration is three security questions and no email OTP, so there is no
verification page to send anyone to. Any flow that wants one has to be built
first and registered before it can be pointed at.

What remains is the admin auto-verify: an admin account is trusted without
having to verify anything.
"""


class VerificationMiddleware:
	"""Auto-verifies admin accounts.

	Customer accounts are NOT gated. `CustomUser.email_verified` is set at
	signup and is now informational only - nothing enforces it. If a real
	verification flow is wanted it has to be built and registered first; see
	the module docstring.
	"""

	def __init__(self, get_response):
		self.get_response = get_response

	def __call__(self, request):
		if request.user.is_authenticated:
			user = request.user
			# Admins are trusted without verification.
			if getattr(user, 'role', None) == 'admin':
				if not user.email_verified or not user.phone_verified:
					user.email_verified = True
					user.phone_verified = True
					user.save(update_fields=['email_verified', 'phone_verified'])

		response = self.get_response(request)

		# Add cache headers to prevent back button issues
		# Only for HTML pages, not static files
		if not request.path.startswith(('/static/', '/media/')):
			response['Cache-Control'] = 'no-cache, no-store, must-revalidate, private'
			response['Pragma'] = 'no-cache'
			response['Expires'] = '0'

		return response
