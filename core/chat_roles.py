def _is_admin(user):
    """Check if user is admin (staff/superuser/explicit 'admin' role)."""
    if not user:
        return False
    return (
        getattr(user, 'is_staff', False)
        or getattr(user, 'is_superuser', False)
        or getattr(user, 'role', None) == 'admin'
    )


def _is_vendor(user):
    """Check if user has vendor membership (store ownership/membership)."""
    if not user:
        return False
    memberships = getattr(user, 'store_memberships', None)
    return memberships is not None and memberships.exists()


def get_chat_role(user):
    """
    Return one of: 'admin', 'vendor', 'customer', None (guest).

    Priority: admin > vendor > customer > None
    Admin check includes: is_staff, is_superuser, or role=='admin'.
    Vendor check: has store_memberships that exist.
    Customer is the default for any authenticated user who is not admin/vendor.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return None

    if _is_admin(user):
        return 'admin'

    if _is_vendor(user):
        return 'vendor'

    return 'customer'