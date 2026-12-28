import os
from django.core.cache import cache
from core.models import SiteContent

CACHE_TTL = int(os.getenv('CACHE_TTL', '300'))


def _cached_sitecontent(key):
    return cache.get_or_set(f'site_content_{key}', lambda: SiteContent.objects.filter(key=key).first(), CACHE_TTL)


def site_contact(request):
    contact = _cached_sitecontent('contact')
    contact_email = contact.email if contact else ''

    def _normalize(platform, val):
        if not val:
            return None
        v = val.strip()
        # If already a complete URL, return it
        if v.startswith('http://') or v.startswith('https://'):
            return v
        # Handle wa.me links without protocol
        if v.startswith('wa.me'):
            return f'https://{v}'
        # Remove @ prefix
        if v.startswith('@'):
            v = v[1:]
        if platform == 'twitter':
            return f'https://twitter.com/{v}'
        if platform == 'instagram':
            return f'https://instagram.com/{v}'
        if platform == 'facebook':
            return f'https://facebook.com/{v}'
        if platform == 'whatsapp':
            # Extract only digits from the phone number
            digits = ''.join(ch for ch in v if ch.isdigit())
            if digits:
                # If number starts with 0, assume Nigerian number and add country code 234
                if digits.startswith('0'):
                    digits = '234' + digits[1:]
                return f'https://wa.me/{digits}'
            # If no digits found, return None to skip this entry
            return None
        return v

    social_items = []
    if contact and hasattr(contact, 'social') and contact.social:
        soc = contact.social if isinstance(contact.social, dict) else {}
        for platform, val in soc.items():
            url = _normalize(platform, val)
            if url:
                social_items.append({'platform': platform, 'url': url})
    elif contact and contact.social_links:
        for l in [l.strip() for l in contact.social_links.split(',') if l.strip()]:
            platform = 'link'
            if 'twitter.com' in l:
                platform = 'twitter'
            elif 'instagram.com' in l:
                platform = 'instagram'
            elif 'facebook.com' in l:
                platform = 'facebook'
            elif 'wa.me' in l or 'whatsapp' in l:
                platform = 'whatsapp'
            social_items.append({'platform': platform, 'url': l})

    whatsapp_item = next((s for s in social_items if s['platform'] == 'whatsapp'), None)
    contact_whatsapp = whatsapp_item['url'] if whatsapp_item else None
    
    # Add email to social items if available
    if contact_email:
        social_items.append({'platform': 'email', 'url': f'mailto:{contact_email}'})
    
    # Get announcement text from any SiteContent that has it (typically homepage_banner)
    announcement_text = ''
    content_with_announcement = cache.get_or_set(
        'site_content_announcement',
        lambda: SiteContent.objects.filter(announcement_text__isnull=False).exclude(announcement_text='').first(),
        CACHE_TTL
    )
    if content_with_announcement:
        announcement_text = content_with_announcement.announcement_text

    # Get background style for global theming
    homepage_banner = _cached_sitecontent('homepage_banner')
    background_style = homepage_banner.background_style if homepage_banner else 'gradient_blue'
    
    # Get announcement bar items (from homepage_banner)
    announcement_bar_item1 = homepage_banner.announcement_bar_item1 if homepage_banner and homepage_banner.announcement_bar_item1 else "Free shipping on orders over ₦15,000"
    announcement_bar_item2 = homepage_banner.announcement_bar_item2 if homepage_banner and homepage_banner.announcement_bar_item2 else "Use code OLID10 for 10% off"
    announcement_bar_item3 = homepage_banner.announcement_bar_item3 if homepage_banner and homepage_banner.announcement_bar_item3 else "Secure checkout guaranteed"
    
    # Theme color mapping
    theme_colors = {
        'gradient_blue': {
            'primary': '#1e3a8a',
            'primary_light': '#3b82f6',
            'primary_dark': '#1e40af',
            'accent': '#60a5fa',
            'accent_light': '#93c5fd',
        },
        'gradient_purple': {
            'primary': '#581c87',
            'primary_light': '#a855f7',
            'primary_dark': '#7e22ce',
            'accent': '#c084fc',
            'accent_light': '#e9d5ff',
        },
        'gradient_orange': {
            'primary': '#ea580c',
            'primary_light': '#fb923c',
            'primary_dark': '#c2410c',
            'accent': '#fdba74',
            'accent_light': '#fed7aa',
        },
        'gradient_green': {
            'primary': '#166534',
            'primary_light': '#22c55e',
            'primary_dark': '#15803d',
            'accent': '#4ade80',
            'accent_light': '#86efac',
        },
        'animated_gradient': {
            'primary': '#e73c7e',
            'primary_light': '#ee7752',
            'primary_dark': '#23a6d5',
            'accent': '#23d5ab',
            'accent_light': '#93c5fd',
        },
        'particles': {
            'primary': '#8B7355',
            'primary_light': '#A8916D',
            'primary_dark': '#6B5A45',
            'accent': '#D4AF37',
            'accent_light': '#E5C76B',
        },
        'waves': {
            'primary': '#1e3a8a',
            'primary_light': '#3b82f6',
            'primary_dark': '#1e40af',
            'accent': '#60a5fa',
            'accent_light': '#93c5fd',
        },
		'sunset_blur': {
			'primary': '#ff5f6d',
			'primary_light': '#ff9966',
			'primary_dark': '#e23e57',
			'accent': '#ffd6a5',
			'accent_light': '#ffe8d6',
		},
		'neon_pulse': {
			'primary': '#00f5a0',
			'primary_light': '#7CFFCB',
			'primary_dark': '#00c27a',
			'accent': '#7C3AED',
			'accent_light': '#A78BFA',
		},
		'stellar_night': {
			'primary': '#0b1020',
			'primary_light': '#1f2a44',
			'primary_dark': '#050618',
			'accent': '#9be3ff',
			'accent_light': '#cfeeff',
		},
        'gradient_black': {
            'primary': '#111111',
            'primary_light': '#333333',
            'primary_dark': '#000000',
            'accent': '#ffffff',
            'accent_light': '#e5e5e5',
        },
        'velvet_cake': {
            'primary': '#1a0000',
            'primary_light': '#4a0000',
            'primary_dark': '#0a0000',
            'accent': '#881313',
            'accent_light': '#fb6b6b',
        },
        'midnight_noir': {
            'primary': '#000000',
            'primary_light': '#1a1a1a',
            'primary_dark': '#000000',
            'accent': '#ffffff',
            'accent_light': '#e5e5e5',
        },
        'velvet_night': {
            'primary': '#0b002b',
            'primary_light': '#1a0033',
            'primary_dark': '#000000',
            'accent': '#a855f7',
            'accent_light': '#c084fc',
        },
        'dark_matter': {
            'primary': '#000000',
            'primary_light': '#0a0a2a',
            'primary_dark': '#000000',
            'accent': '#00ff88',
            'accent_light': '#4ade80',
        },
        'liquid_metal': {
            'primary': '#0f172a',
            'primary_light': '#334155',
            'primary_dark': '#020612',
            'accent': '#cbd5e1',
            'accent_light': '#e2e8f0',
        },
        'glass_morphism': {
            'primary': '#0f172a',
            'primary_light': '#1e293b',
            'primary_dark': '#020612',
            'accent': '#ffffff',
            'accent_light': '#e5e7eb',
        },
        'geometric_grid': {
            'primary': '#111827',
            'primary_light': '#1f2937',
            'primary_dark': '#030712',
            'accent': '#6366f1',
            'accent_light': '#a5b4fc',
        },
        'cyber_grid': {
            'primary': '#000000',
            'primary_light': '#0a0a0a',
            'primary_dark': '#000000',
            'accent': '#00ff88',
            'accent_light': '#4ade80',
        },
        'video': {
			'primary': '#1e3a8a',
			'primary_light': '#3b82f6',
			'primary_dark': '#1e40af',
			'accent': '#60a5fa',
			'accent_light': '#93c5fd',
		},
    }
    
    active_theme = theme_colors.get(background_style, theme_colors['particles'])

    # Get site settings for global use across all templates
    site_settings = _cached_sitecontent('site_settings')
    site_name = site_settings.site_name if site_settings and site_settings.site_name else 'Olid Stores'
    site_tagline = site_settings.site_tagline if site_settings and site_settings.site_tagline else ''
    site_logo = site_settings.site_logo if site_settings and site_settings.site_logo else None
    favicon = site_settings.favicon if site_settings and site_settings.favicon else None
    footer_text = site_settings.footer_text if site_settings and site_settings.footer_text else ''
    store_address = site_settings.store_address if site_settings and site_settings.store_address else ''
    business_hours = site_settings.business_hours if site_settings and site_settings.business_hours else ''
    free_shipping_threshold = site_settings.free_shipping_threshold if site_settings else 0
    return_policy_days = site_settings.return_policy_days if site_settings else 7
    delivery_time_estimate = (site_settings.delivery_time_estimate if site_settings else '') or '1-5 days'
    site_meta_description = site_settings.meta_description if site_settings and site_settings.meta_description else ''
    site_meta_keywords = site_settings.meta_keywords if site_settings and site_settings.meta_keywords else ''
    scroll_animations_enabled = bool(site_settings.scroll_animations_enabled) if site_settings else True
    
    # Get contact phone from contact SiteContent
    contact_phone = contact.phone if contact and contact.phone else ''
    
    # Build comprehensive social links from contact section only
    all_social = {}
    if contact:
        if contact.twitter_handle:
            all_social['twitter'] = _normalize('twitter', contact.twitter_handle)
        if contact.instagram_handle:
            all_social['instagram'] = _normalize('instagram', contact.instagram_handle)
        if contact.facebook_handle:
            all_social['facebook'] = _normalize('facebook', contact.facebook_handle)
        if contact.whatsapp_number:
            all_social['whatsapp'] = _normalize('whatsapp', contact.whatsapp_number)
        if contact.tiktok_handle:
            all_social['tiktok'] = contact.tiktok_handle if contact.tiktok_handle.startswith('http') else f'https://tiktok.com/@{contact.tiktok_handle.strip("@")}'
        if contact.youtube_handle:
            all_social['youtube'] = contact.youtube_handle if contact.youtube_handle.startswith('http') else f'https://youtube.com/{contact.youtube_handle}'

    return {
        'contact_email': contact_email,
        'contact_phone': contact_phone,
        'contact_whatsapp': contact_whatsapp,
        'contact_social_list': social_items,
        'announcement_text': announcement_text,
        'announcement_bar_item1': announcement_bar_item1,
        'announcement_bar_item2': announcement_bar_item2,
        'announcement_bar_item3': announcement_bar_item3,
        'site_theme': background_style,
        'theme_colors': active_theme,
        # Site settings
        'site_name': site_name,
        'site_tagline': site_tagline,
        'site_logo': site_logo,
        'favicon': favicon,
        'footer_text': footer_text,
        'store_address': store_address,
        'business_hours': business_hours,
        'free_shipping_threshold': free_shipping_threshold,
        'return_policy_days': return_policy_days,
        'delivery_time_estimate': delivery_time_estimate,
        'all_social_links': all_social,
        # SEO fields
        'site_meta_description': site_meta_description,
        'site_meta_keywords': site_meta_keywords,
        # Scroll animations
        'scroll_animations_enabled': scroll_animations_enabled,
    }


def customer_notifications(request):
	"""Context processor for customer notification counts and vendor navigation."""
	if not request.user.is_authenticated:
		# Clear any stale login-triggered popup flag for anonymous sessions.
		if getattr(request, 'session', None) is not None:
			request.session.pop('show_draft_vendor_popup', None)
		return {
			'customer_unread_notifications': 0,
			'has_vendor_membership': False,
			'own_vendor_store': None,
			'show_draft_vendor_popup': None,
		'draft_disapproval_reason': None,
		}

	from stores.models import StoreMembership

	has_vendor_membership = StoreMembership.objects.filter(user=request.user).exists()  # scoping:ignore membership existence only controls vendor navigation

	# The shop this account owns, when it owns exactly one. A vendor's header
	# says "My shop" and links at that shop, so the template needs the row
	# rather than the boolean it already had. Resolved here, beside the
	# membership query that already proves one exists, so it costs a single
	# extra lookup rather than a new query of its own on every page.
	own_vendor_store = None
	if has_vendor_membership:
		from stores.scopes import vendor_store_for
		try:
			own_vendor_store = vendor_store_for(request.user)
		except Exception:
			own_vendor_store = None

	is_customer = (
		getattr(request.user, 'role', None) == 'customer'
		or has_vendor_membership
	)
	show_draft_vendor_popup = request.session.pop('show_draft_vendor_popup', None)
	draft_disapproval_reason = request.session.pop('draft_disapproval_reason', None)
	if not is_customer:
		return {
			'customer_unread_notifications': 0,
			'has_vendor_membership': has_vendor_membership,
			'own_vendor_store': own_vendor_store,
			'show_draft_vendor_popup': show_draft_vendor_popup,
		'draft_disapproval_reason': draft_disapproval_reason,
		}

	try:
		from users.models_notification import Notification
		from django.db.models import Q

		# Cache the unread count per user for 60 seconds
		cache_key = f'customer_unread_notifications_{request.user.id}'
		unread_count = cache.get(cache_key)
		if unread_count is None:
			unread_count = Notification.objects.filter(
				Q(user=request.user) | Q(user__isnull=True),
				is_read=False
			).count()
			cache.set(cache_key, unread_count, 60)

		return {
			'customer_unread_notifications': unread_count,
			'has_vendor_membership': has_vendor_membership,
			'own_vendor_store': own_vendor_store,
			'show_draft_vendor_popup': show_draft_vendor_popup,
		'draft_disapproval_reason': draft_disapproval_reason,
		}
	except Exception:
		return {
			'customer_unread_notifications': 0,
			'has_vendor_membership': has_vendor_membership,
			'own_vendor_store': own_vendor_store,
			'show_draft_vendor_popup': show_draft_vendor_popup,
		'draft_disapproval_reason': draft_disapproval_reason,
		}