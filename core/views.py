import json
import logging
import os
from django.http import JsonResponse
from django.views.generic import TemplateView
from django.shortcuts import render, redirect
from django.db.models import Count, Prefetch, Avg
from django.core.cache import cache
import threading
from products.models import Product
from core.models import SiteContent
from core.chat_roles import get_chat_role

logger = logging.getLogger('core.chat')


def keepalive(request):
    return JsonResponse({'status': 'ok'})


CACHE_TTL = int(os.getenv('CACHE_TTL', '300'))


def _get_sitecontent(key):
    return cache.get_or_set(f'site_content_{key}', lambda: SiteContent.objects.filter(key=key).first(), CACHE_TTL)


def _async_send_mail(subject, message, from_email, recipient_list):
    try:
        from django.core.mail import send_mail
        send_mail(subject, message, from_email, recipient_list)
    except Exception:
        pass


class FAQView(TemplateView):
    template_name = 'faq.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        faq = _get_sitecontent('faq')
        context['faq_title'] = faq.title if faq else 'Frequently Asked Questions'
        context['faq_content'] = faq.content if faq else ''
        context['faq_updated'] = faq.updated_at if faq else None
        return context


class PrivacyPolicyView(TemplateView):
    template_name = 'privacy_policy.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        privacy = _get_sitecontent('privacy')
        context['privacy_title'] = privacy.title if privacy else 'Privacy Policy'
        context['privacy_content'] = privacy.content if privacy else ''
        context['privacy_updated'] = privacy.updated_at if privacy else None
        return context


class TermsConditionsView(TemplateView):
    template_name = 'terms_conditions.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        terms = _get_sitecontent('terms')
        context['terms_title'] = terms.title if terms else 'Terms & Conditions'
        context['terms_content'] = terms.content if terms else ''
        context['terms_updated'] = terms.updated_at if terms else None
        return context

class HomeView(TemplateView):
    template_name = 'core/home.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        
        # Cache featured products for 10 minutes, per shop.
        # Scoped to the platform's own shop: the homepage is the platform's
        # storefront, not a cross-shop listing, so it must not publish a shop
        # that opted out of both the directory and the catalog.
        from products.models import Product
        from stores.publication import shop_published_products
        from stores.utils import get_default_store
        from stores.context_processors import SESSION_KEY
        from stores.models import Store, StoreStatus

        # Determine which shop's products to show on the home page.
        # If the customer has visited a shop, use that shop's products.
        # If that shop has no products, fall back to a mix of all shops.
        # If no shop visited, use the default (platform) store.
        # A logged-in vendor sees their own shop by default.
        _homepage_store = None
        _vendor_own_store = None
        if self.request.user.is_authenticated:
            from stores.scopes import vendor_store_for
            _vendor_own_store = vendor_store_for(self.request.user)
        slug = self.request.session.get(SESSION_KEY)
        if slug:
            if self.request.user.is_authenticated:
                _homepage_store = Store.objects.filter(slug=slug, status=StoreStatus.ACTIVE).first()
                if _homepage_store is None:
                    _homepage_store = Store.objects.filter(slug=slug, owner=self.request.user).first()
            else:
                _homepage_store = Store.objects.filter(slug=slug, status=StoreStatus.ACTIVE).first()

        if _homepage_store is None:
            _homepage_store = _vendor_own_store or get_default_store()

        _cache_key = f'homepage_featured_products_{_homepage_store.pk}'
        featured_products = cache.get(_cache_key)
        if featured_products is None:
            published = shop_published_products(_homepage_store)
            featured_products = list(
                published
                .select_related('category', 'store')
                .prefetch_related('reviews')
                .annotate(
                    avg_rating=Avg('reviews__rating'),
                    review_count=Count('reviews', distinct=True),
                )
                .order_by('-created_at')[:8]
            )
            cache.set(_cache_key, featured_products, 600)
        context['featured_products'] = featured_products
        context['homepage_store'] = _homepage_store
        context['no_products_available'] = len(featured_products) == 0

        # Ensure last_visited_shop is available in template context
        from stores.context_processors import last_visited_shop as _lvs
        context.update(_lvs(self.request))

        # The home page's featured showcase rotates its cards
        # through this whole pool in the browser, so the product
        # data travels alongside the rendered cards as JSON.
        def _featured_payload(product):
            try:
                url = product.get_absolute_url()
            except Exception:
                url = None
            return {
                'id': product.id,
                'name': product.name,
                # Decimal is not JSON-serializable; the browser
                # only needs the rounded naira figure anyway.
                'price': float(product.price),
                'url': url,
                'image': product.primary_image.url if product.primary_image else None,
                'category': product.category.name if product.category else None,
            }

        context['featured_products_json'] = json.dumps(
            [_featured_payload(product) for product in featured_products]
        )

        
        # Add homepage banner content and banner images
        from core.models import BannerImage
        banner = _get_sitecontent('homepage_banner')
        default_title = 'Everything You Need, All in One Place'
        # Personalise the hero for the vendor's shop currently being browsed:
        # keep the platform brand, but lead with that shop's name so it is clear
        # whose store the customer is looking at.
        if _homepage_store is not None and _homepage_store != get_default_store():
            context['homepage_banner_title'] = f'Welcome to {_homepage_store.name}'
            context['homepage_banner_content'] = (
                f'{_homepage_store.name} — on Olid Stores. '
                'Your shop, your products, your customers.'
            )
            context['homepage_banner_badge'] = 'Your Shop'
        else:
            context['homepage_banner_title'] = banner.title if banner and banner.title else default_title
            context['homepage_banner_content'] = banner.content if banner else ''
            context['homepage_banner_badge'] = 'New Arrival'
        context['banner_background_style'] = banner.background_style if banner else 'gradient_blue'
        context['banner_background_video'] = banner.background_video if banner else None
        
        # Cache banner images for 30 minutes
        banner_images = cache.get('homepage_banner_images')
        if banner_images is None:
            banner_images = list(BannerImage.objects.filter(is_active=True).order_by('order', '-created_at'))
            cache.set('homepage_banner_images', banner_images, 1800)
        context['banner_images'] = banner_images
        
        # hero images for floating product mockups - cache for 30 minutes
        from core.models import HeroImage
        hero_images = cache.get('homepage_hero_images')
        if hero_images is None:
            hero_images = list(HeroImage.objects.filter(is_active=True).order_by('order', '-created_at'))
            cache.set('homepage_hero_images', hero_images, 1800)
        context['hero_images'] = hero_images
        # Show the categories belonging to the shop being viewed on the
        # homepage (the vendor's own shop, or the shop a customer entered),
        # so the "Explore Collections" section reflects that shop rather
        # than always the platform default store.
        from products.models import Category
        _category_store = _homepage_store
        if _category_store is None:
            from stores.utils import get_default_store
            _category_store = get_default_store()
        categories = Category.objects.filter(store=_category_store).prefetch_related(
            Prefetch('products', queryset=Product.objects.filter(image__isnull=False).only('id', 'image'), to_attr='image_products')
        ).annotate(product_count=Count('products'))
        previews = []
        for category in categories:
            prod = category.image_products[0] if getattr(category, 'image_products', None) else None
            previews.append({
                'category': category,
                'image_url': prod.image.url if prod and prod.image else None,
                'count': category.product_count,
            })
        context['categories_preview'] = previews
        context['homepage_category_count'] = len(previews)
        context['homepage_stats'] = [
            {'value': len(previews), 'label': banner.homepage_stat1_label if banner and banner.homepage_stat1_label else 'Categories'},
            {'value': banner.homepage_stat2_value if banner and banner.homepage_stat2_value else '500+', 'label': banner.homepage_stat2_label if banner and banner.homepage_stat2_label else 'Premium Products'},
            {'value': banner.homepage_stat3_value if banner and banner.homepage_stat3_value else '24/7', 'label': banner.homepage_stat3_label if banner and banner.homepage_stat3_label else 'Customer Support'},
            {'value': banner.homepage_stat4_value if banner and banner.homepage_stat4_value else '100%', 'label': banner.homepage_stat4_label if banner and banner.homepage_stat4_label else 'Quality Guarantee'},
        ]
        # data URI placeholder (neutral SVG)
        placeholder_svg = "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='600' height='400'><rect width='100%' height='100%' fill='%23f0f0f0'/><text x='50%' y='50%' fill='%23999' font-size='24' text-anchor='middle' dy='.3em'>No image</text></svg>"
        context['placeholder_data_uri'] = placeholder_svg
        context['page_title'] = "Welcome to Olid Stores - Quality at Great Prices"
        return context


class AboutView(TemplateView):
    template_name = 'core/about.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        about = _get_sitecontent('about')
        context['about_content'] = about.content if about else ''
        context['about_title'] = about.title if about else 'About Olid Stores'
        # Team members
        from core.models import TeamMember
        context['team_members'] = TeamMember.objects.filter(is_active=True).order_by('order')[:12]
        # Basic company structured data
        from django.conf import settings
        org = {
            '@context': 'http://schema.org',
            '@type': 'Organization',
            'name': getattr(settings, 'SITE_NAME', 'Olid Stores'),
            'url': getattr(settings, 'SITE_URL', ''),
            'contactPoint': [{
                '@type': 'ContactPoint',
                'contactType': 'customer support',
                'telephone': about.phone if about and about.phone else '',
                'email': about.email if about and about.email else ''
            }]
        }
        import json
        context['about_structured_data'] = org
        context['about_structured_data_json'] = json.dumps(org)
        return context


class ContactPageView(TemplateView):
    template_name = 'core/contact.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        contact = _get_sitecontent('contact')
        context['contact_content'] = contact.content if contact else ''
        context['contact_title'] = contact.title if contact else 'Contact Us'
        context['contact_phone'] = contact.phone if contact else ''
        context['contact_email'] = contact.email if contact else ''

        def _normalize(platform, val):
            if not val:
                return None
            v = val.strip()
            if v.startswith('http') or v.startswith('wa.me'):
                return v
            # Remove leading @ from handles
            if v.startswith('@'):
                v = v[1:]
            # Build URLs based on platform
            if platform == 'twitter':
                return f'https://twitter.com/{v}'
            if platform == 'instagram':
                return f'https://instagram.com/{v}'
            if platform == 'facebook':
                return f'https://facebook.com/{v}'
            if platform == 'whatsapp':
                # Normalize phone number: remove non-digits and ensure it starts with country code
                digits = ''.join(ch for ch in v if ch.isdigit())
                if digits:
                    return f'https://wa.me/{digits}'
                return v
            # Default: return raw value or assume it's a URL
            return v

        # Prefer structured social dict if present
        social_items = []
        if contact and hasattr(contact, 'social') and contact.social:
            soc = contact.social if isinstance(contact.social, dict) else {}
            for platform, val in soc.items():
                url = _normalize(platform, val)
                if url:
                    social_items.append({'platform': platform, 'url': url})
        elif contact and contact.social_links:
            # Fallback to legacy comma-separated URLs
            for l in [l.strip() for l in contact.social_links.split(',') if l.strip()]:
                # Try to guess platform from URL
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

        context['contact_social_list'] = social_items
        # WhatsApp
        whatsapp_item = next((s for s in social_items if s['platform'] == 'whatsapp'), None)
        context['contact_whatsapp'] = whatsapp_item['url'] if whatsapp_item else None
        context['contact_map'] = ''  # Map is now fixed in template
        return context

class GalleryView(TemplateView):
    template_name = 'core/gallery.html'

    def get_context_data(self, **kwargs):
        from products.models import Product, ProductImage
        context = super().get_context_data(**kwargs)
        # Scoped to the platform's own store, for the same reason as the
        # category grid above: the homepage is the platform's storefront, not
        # a cross-shop listing.
        from stores.utils import get_default_store
        platform_store = get_default_store()
        product_images = (
            ProductImage.objects
            .select_related('product')
            .filter(product__store=platform_store)
        )
        if product_images.exists():
            context['gallery_images'] = list(product_images)
        else:
            # Fallback: only products that actually have an image
            context['gallery_products'] = (
                Product.objects
                .filter(store=platform_store)
                .exclude(image='')
                .exclude(image__isnull=True)
            )
        return context


# ── Chat AJAX views ───────────────────────────────────────────────────────────

from django.http import JsonResponse
from django.views.decorators.http import require_POST, require_http_methods
import json


def _json_body(request):
    """Parse JSON body, fall back to POST dict."""
    try:
        return json.loads(request.body)
    except Exception:
        return request.POST


def _get_conversation(request, conv_id):
    """Fetch a conversation only if the requester actually owns it.

    A signed-in user matches on ``user``. A guest matches on ``session_key``,
    and only ever on a conversation that has no user at all. Without that
    ``user__isnull=True`` guard a signed-in thread matches a blank
    ``session_key`` too, so logging out - which drops the session cookie and
    leaves ``session_key`` as ``''`` - handed the previous account's messages
    to the anonymous browser that still held the conversation id.
    """
    from core.models import ChatConversation

    qs = ChatConversation.objects.filter(pk=conv_id)
    if request.user.is_authenticated:
        return qs.filter(user=request.user).first()
    session_key = request.session.session_key or ''
    if not session_key:
        return None
    return qs.filter(user__isnull=True, session_key=session_key).first()


def _vendor_chat_present(store_id):
    """True if the vendor who owns this shop is currently on their chat inbox."""
    from django.core.cache import cache
    return bool(cache.get(f'vendor_chat_present_{store_id}'))


@require_POST
def chat_start(request):
    """Start a new chat conversation and post the first customer message."""
    from core.models import ChatConversation, ChatMessage

    data = _json_body(request)
    name = (data.get('name') or '').strip()
    email = (data.get('email') or '').strip()
    subject = (data.get('subject') or 'Support Request').strip()
    message_text = (data.get('message') or '').strip()

    if not message_text:
        return JsonResponse({'success': False, 'error': 'Message is required.'}, status=400)

    # Ensure session exists so guests can be tracked
    if not request.session.session_key:
        request.session.create()
    session_key = request.session.session_key or ''

    # A conversation started inside a shop belongs to that shop, so the vendor
    # can see it and no other vendor can. A conversation started anywhere else
    # is platform-level and stays store-less.
    shop = getattr(request, 'shop', None)

    if request.user.is_authenticated:
        conv = ChatConversation.objects.create(
            user=request.user,
            store=shop,
            subject=subject,
            status='open',
        )
    else:
        if not name:
            return JsonResponse({'success': False, 'error': 'Name is required.'}, status=400)
        conv = ChatConversation.objects.create(
            guest_name=name,
            guest_email=email,
            store=shop,
            session_key=session_key,
            subject=subject,
            status='open',
        )

    customer_msg = ChatMessage.objects.create(
        conversation=conv,
        sender_type='customer',
        assistant_mode=_chat_audience(request),
        sender_name=conv.display_name,
        message=message_text,
    )

    # ── Welcome message from bot ──────────────────────────────────────────────
    _send_welcome_message(conv, request=request)

    # ── Auto-reply bot ────────────────────────────────────────────────────────
    # If the vendor who owns this shop is currently on their chat inbox, they
    # handle the reply themselves; the bot stays quiet. Otherwise the bot
    # answers immediately.
    tier = None
    if conv.store_id is None or not _vendor_chat_present(conv.store_id):
        tier = _try_auto_reply(conv, message_text, request)
    logger.info('chat_start conv=%s tier=%s', conv.pk, tier)

    return JsonResponse({
        'success': True,
        'conversation_id': conv.pk,
        'display_name': conv.display_name,
        'message_id': customer_msg.pk,
        'message_created_at': customer_msg.created_at.isoformat(),
        'tier': tier,
        'handoff': tier == 'tier3',
    })


@require_POST
def chat_send(request):
    """Send a subsequent message inside an existing conversation (customer side)."""
    from core.models import ChatConversation, ChatMessage

    data = _json_body(request)
    conv_id = data.get('conversation_id')
    message_text = (data.get('message') or '').strip()

    if not message_text:
        return JsonResponse({'success': False, 'error': 'Message is required.'}, status=400)

    if not conv_id:
        return JsonResponse({'success': False, 'error': 'conversation_id required.'}, status=400)

    conv = _get_conversation(request, conv_id)

    if not conv:
        return JsonResponse({'success': False, 'error': 'Conversation not found.'}, status=404)

    if conv.status == 'closed':
        return JsonResponse({'success': False, 'error': 'This conversation is closed.'}, status=400)

    msg = ChatMessage.objects.create(
        conversation=conv,
        sender_type='customer',
        assistant_mode=_chat_audience(request),
        sender_name=conv.display_name,
        message=message_text,
    )
    conv.save()  # refresh updated_at

    # ── Auto-reply bot ────────────────────────────────────────────────────────
    tier = None
    if conv.store_id is None or not _vendor_chat_present(conv.store_id):
        tier = _try_auto_reply(conv, message_text, request)
    logger.info('chat_send conv=%s tier=%s', conv.pk, tier)

    return JsonResponse({
        'success': True,
        'message_id': msg.pk,
        'created_at': msg.created_at.isoformat(),
        'tier': tier,
        'handoff': tier == 'tier3',
    })


def _ensure_default_auto_replies():
    """Create a trimmed baseline set of ~28 high-value auto-reply rules when none exist."""
    from core.models import ChatAutoReply

    if ChatAutoReply.objects.filter(is_active=True).exists():
        return

    defaults = [
        {
            'category': 'general', 'priority': 10, 'is_active': True,
            'question': 'Greeting - Hello',
            'keywords': 'hello, hi, hey, good morning, good afternoon, good evening',
            'response': 'Hello! Welcome to our store. How can I help you today?',
        },
        {
            'category': 'general', 'priority': 10, 'is_active': True,
            'question': 'How Are You',
            'keywords': 'how are you, how are u, how r you, how r u, how you doing, how u doing, how far',
            'response': 'I am doing great, thank you for asking! I am here and ready to help you. What can I do for you today?',
        },
        {
            'category': 'general', 'priority': 10, 'is_active': True,
            'question': 'Farewell - Bye Goodbye',
            'keywords': 'bye, goodbye, see you, take care, later, good night',
            'response': 'Goodbye! Thank you for chatting with us. Have a wonderful day!',
        },
        {
            'category': 'general', 'priority': 10, 'is_active': True,
            'question': 'Thank You',
            'keywords': 'thank you, thanks, thank u, thankyou, thx, ty, much appreciated, appreciate it',
            'response': 'You are very welcome! It is our pleasure to assist you. Is there anything else I can help you with?',
        },
        {
            'category': 'orders', 'priority': 20, 'is_active': True,
            'question': 'Where Is My Order / Order Tracking',
            'keywords': (
                'where is my order, track my order, order tracking, where is my package, '
                'order status, check my order, track order, my order, order update, '
                'has my order shipped, did my order ship, when will my order arrive, '
                'order not arrived, order not delivered, where my order, '
                'i have not received my order, order taking too long'
            ),
            'response': (
                'To track your order, go to your account and click My Orders to see the latest status. '
                'If you have your order number handy, share it here and our team will look it up for you right away!'
            ),
        },
        {
            'category': 'orders', 'priority': 17, 'is_active': True,
            'question': 'How Long Does Delivery Take',
            'keywords': (
                'delivery time, how long delivery, when will it arrive, how long does shipping take, '
                'delivery days, how many days delivery, how long will it take, when will i receive, '
                'when will i get my order, estimated delivery, expected delivery, delivery duration, '
                'how long shipping, delivery how long, fast delivery, quick delivery'
            ),
            'response': (
                'Delivery takes 1-5 days after dispatch. '
                'You will receive a tracking notification once your order is dispatched!'
            ),
        },
        {
            'category': 'orders', 'priority': 16, 'is_active': True,
            'question': 'Cancel My Order',
            'keywords': (
                'cancel order, cancel my order, i want to cancel, how to cancel, '
                'order cancellation, stop my order, undo order, reverse order, '
                'cancel purchase, how do i cancel, i need to cancel, please cancel my order'
            ),
            'response': (
                'You can cancel your order within 1 hour of placing it. '
                'Go to My Orders in your account and click Cancel Order. '
                'After 1 hour the order may already be in processing — '
                'contact us immediately and we will do our best to help you!'
            ),
        },
        {
            'category': 'orders', 'priority': 16, 'is_active': True,
            'question': 'Modify or Change Order',
            'keywords': (
                'change order, modify order, edit order, update order, ordered wrong item, '
                'wrong size, wrong colour, wrong color, wrong address, change delivery address, '
                'update address, change my order, i made a mistake on my order'
            ),
            'response': (
                'To modify your order, please contact us as soon as possible since orders are processed quickly. '
                'If your order has not shipped yet, we can make changes for you. '
                'Share your order number and we will sort it out!'
            ),
        },
        {
            'category': 'orders', 'priority': 22, 'is_active': True,
            'question': 'Received Wrong Item',
            'keywords': (
                'wrong item, received wrong, wrong product, not what i ordered, '
                'different from what i ordered, got wrong item, sent wrong item, '
                'incorrect item, wrong thing, they sent me wrong, this is not what i ordered'
            ),
            'response': (
                'We sincerely apologise for sending the wrong item! '
                'Please take a photo of what you received and contact our support team. '
                'We will arrange a free exchange and correct delivery right away at no extra cost to you.'
            ),
        },
        {
            'category': 'orders', 'priority': 22, 'is_active': True,
            'question': 'Damaged or Defective Item',
            'keywords': (
                'damaged order, broken item, item damaged, damaged product, package damaged, '
                'arrived broken, came broken, defective, not working, faulty, '
                'item not working, product broken, received damaged, item is damaged'
            ),
            'response': (
                'We are so sorry your item arrived damaged! '
                'Please take clear photos of the damage and send them to our support. '
                'We will replace it or issue a full refund immediately. Your satisfaction is our priority!'
            ),
        },
        {
            'category': 'orders', 'priority': 13, 'is_active': True,
            'question': 'How To Place An Order',
            'keywords': (
                'how to order, how to buy, how do i order, how to place order, ordering process, '
                'steps to order, how do i buy, how to purchase, place an order, how do i purchase, '
                'buying process, i want to buy'
            ),
            'response': (
                'Placing an order is simple! '
                '1. Browse our products and click Add to Cart '
                '2. Review your cart and click Checkout '
                '3. Enter your delivery address '
                '4. Choose your payment method and complete payment '
                '5. You will receive an order confirmation email instantly! '
                'Need help? We are here every step of the way.'
            ),
        },
        {
            'category': 'payment', 'priority': 15, 'is_active': True,
            'question': 'Payment Methods Accepted',
            'keywords': (
                'payment methods, how to pay, ways to pay, accepted payment, do you accept card, '
                'can i pay with, payment options, how can i pay, bank transfer, card payment, '
                'pay online, paystack, pay on delivery, cash on delivery, what payment, which payment'
            ),
            'response': (
                'We accept the following payment methods: '
                '- Debit/Credit Cards (Visa, Mastercard, Verve) '
                '- Bank Transfer '
                '- Paystack secure online checkout '
                '- Pay on Delivery (available in select areas). '
                'All online payments are 100% secure and encrypted.'
            ),
        },
        {
            'category': 'payment', 'priority': 20, 'is_active': True,
            'question': 'Payment Failed',
            'keywords': (
                'payment failed, payment not successful, transaction failed, payment declined, '
                'card declined, my payment failed, payment error, unable to pay, payment issue, '
                'payment unsuccessful, payment not going through, payment problem, '
                'transaction not successful, cant pay'
            ),
            'response': (
                'Sorry about that! If your payment failed, please try: '
                '1. Double-check your card details '
                '2. Ensure your card is enabled for online transactions '
                '3. Try a different payment method '
                '4. Contact your bank if the error persists. '
                'If you were charged but got no order confirmation, contact us immediately with your transaction reference!'
            ),
        },
        {
            'category': 'payment', 'priority': 25, 'is_active': True,
            'question': 'Charged But No Order Confirmation',
            'keywords': (
                'charged but no order, money deducted no order, payment taken but no order, '
                'debited but no order, money gone but no order, paid but order not placed, '
                'charged twice, double charge, duplicate charge, money left account no order, '
                'i was charged but no order'
            ),
            'response': (
                'Please do not panic! If you were charged but did not receive an order confirmation, '
                'it usually reverses automatically within 24 to 48 hours. '
                'However, please contact us immediately with your transaction reference and '
                'we will investigate and resolve it as a top priority.'
            ),
        },
        {
            'category': 'payment', 'priority': 12, 'is_active': True,
            'question': 'Is Payment Secure',
            'keywords': (
                'is payment safe, is it safe to pay, safe to enter card, secure payment, '
                'is the website safe, is my card safe, payment security, is this site safe, '
                'can i trust this site, is it legit'
            ),
            'response': (
                'Absolutely! All payments are processed through Paystack, '
                'a fully PCI-DSS compliant payment gateway. '
                'Your card details are never stored on our servers. '
                'Shopping with us is 100% safe and secure.'
            ),
        },
        {
            'category': 'returns', 'priority': 18, 'is_active': True,
            'question': 'Return Policy',
            'keywords': (
                'return policy, return item, how to return, can i return, return product, '
                'returns, send back, i want to return, return process, return request, '
                'returning an item, how do i return, what is your return policy'
            ),
            'response': (
                'We have a 7-day return policy. '
                'To return an item: '
                '1. Contact us within 7 days of delivery '
                '2. Item must be unused and in original packaging '
                '3. We will arrange a pickup from your address. '
                'Note: Some items (e.g. personal care products) are non-returnable for hygiene reasons.'
            ),
        },
        {
            'category': 'returns', 'priority': 18, 'is_active': True,
            'question': 'Refund - When and How',
            'keywords': (
                'refund, get my money back, money back, when will i get refund, refund policy, '
                'how long refund, refund time, refund status, when will i be refunded, '
                'when is my refund coming, want a refund, i want my money back'
            ),
            'response': (
                'Refunds are processed within 3 to 7 business days after we receive and inspect your returned item. '
                'The money will be returned to your original payment method. '
                'You will receive an email confirmation once your refund is processed.'
            ),
        },
        {
            'category': 'returns', 'priority': 15, 'is_active': True,
            'question': 'Exchange Item',
            'keywords': (
                'exchange, swap, change product, exchange item, change size, exchange size, '
                'swap product, different size, want different color, change color, '
                'want to swap, exchange for another'
            ),
            'response': (
                'Yes, we offer exchanges! You can exchange an item within 7 days of delivery '
                'for a different size, colour, or product (subject to availability). '
                'Contact us with your order number and we will guide you through the exchange process.'
            ),
        },
        {
            'category': 'products', 'priority': 14, 'is_active': True,
            'question': 'Product Availability / In Stock',
            'keywords': (
                'in stock, available, is it available, do you have, out of stock, '
                'when will it be back, back in stock, restock, restocking, product available, '
                'when available, will it come back, sold out, is this available, is it in stock'
            ),
            'response': (
                'You can check real-time stock availability on the product page. '
                'If an item shows Out of Stock: '
                '- Contact us to be notified when it is back in stock '
                '- Check back in a few days as we restock regularly '
                '- Browse similar items in the same category'
            ),
        },
        {
            'category': 'products', 'priority': 13, 'is_active': True,
            'question': 'What Sizes Are Available',
            'keywords': (
                'sizes available, what sizes, size guide, which sizes, size chart, '
                'do you have my size, size options, available sizes, size range, what size, sizing'
            ),
            'response': (
                'Available sizes are listed on each product page. We typically stock sizes XS to 3XL. '
                'If you are unsure about sizing, check our Size Guide on the product page '
                'or contact us — we are happy to help you pick the right fit!'
            ),
        },
        {
            'category': 'products', 'priority': 14, 'is_active': True,
            'question': 'Product Quality / Authenticity',
            'keywords': (
                'is it original, is it authentic, product quality, is it fake, '
                'are products genuine, original products, quality of products, '
                'real or fake, is it real, are they original'
            ),
            'response': (
                'All our products are 100% genuine and authentic. '
                'We source directly from verified manufacturers and trusted suppliers. '
                'Customer satisfaction and product quality are our top priorities.'
            ),
        },
        {
            'category': 'account', 'priority': 15, 'is_active': True,
            'question': 'Forgot Password / Reset Password',
            'keywords': (
                'forgot password, reset password, cant login, cannot login, lost password, '
                'password reset, change password, update password, i forgot my password, '
                'how to reset password, password help, login problem, cant log in'
            ),
            'response': (
                'To recover your account: '
                '1. Click Forgot Password on the login page '
                '2. Enter your username '
                '3. Answer your security questions to verify your identity '
                '4. You will receive a temporary password to sign in with '
                '(then change it in your account settings). '
                'If your account has no security questions set up, use Reset via email on the recovery page. '
                'If you still have issues, contact us and we will help you get back in!'
            ),
        },
        {
            'category': 'account', 'priority': 13, 'is_active': True,
            'question': 'How To Create An Account',
            'keywords': (
                'create account, register, sign up, make account, how to register, '
                'open account, new account, how do i sign up, how to create, registration, '
                'how to make account'
            ),
            'response': (
                'Creating an account is easy and free! '
                '1. Click Sign Up at the top of the page '
                '2. Fill in your name, email, and password '
                '3. Verify your email address '
                '4. You are ready to shop! '
                'Having an account lets you track orders, save wishlist items, and checkout faster.'
            ),
        },
        {
            'category': 'general', 'priority': 30, 'is_active': True,
            'question': 'Contact Support / Speak To Human',
            'keywords': (
                'contact support, speak to agent, speak to human, speak to someone, contact us, '
                'talk to someone, real person, human agent, customer service, customer care, '
                'support team, speak with agent, connect me to agent, i want to speak, '
                'talk to a person, i need help from a person'
            ),
            'response': (
                'You would like to speak with our team — we would love to help! '
                'Our support team is available: '
                '- Monday to Friday: 8am to 6pm '
                '- Saturday: 9am to 3pm. '
                'You can also send a message via the Contact Us page and we will respond within a few hours. '
                'What is your concern? We are listening!'
            ),
        },
        {
            'category': 'general', 'priority': 10, 'is_active': True,
            'question': 'Store Opening Hours',
            'keywords': (
                'opening hours, business hours, working hours, when are you open, '
                'what time do you open, what time do you close, are you open, store hours, '
                'shop hours, hours of operation, when do you work, when can i reach you'
            ),
            'response': (
                'Our support team is available: '
                '- Monday to Friday: 8am to 6pm '
                '- Saturday: 9am to 3pm '
                '- Sunday: Closed. '
                'You can still browse and place orders 24/7 on our website!'
            ),
        },
        {
            'category': 'general', 'priority': 12, 'is_active': True,
            'question': 'Complaint or Bad Experience',
            'keywords': (
                'complaint, complain, not happy, unhappy, disappointed, bad service, '
                'bad experience, terrible, awful, very bad, this is bad, frustrated, angry, '
                'upset, not satisfied, not good, this is rubbish, this is terrible, poor service'
            ),
            'response': (
                'We are genuinely sorry to hear about your experience and we sincerely apologise. '
                'Your satisfaction is our top priority. Please tell us exactly what happened and '
                'a senior member of our team will personally attend to your issue and make it right. '
                'We truly value you as our customer.'
            ),
        },
        {
            'category': 'general', 'priority': 12, 'is_active': True,
            'question': 'Discount Coupon Promo Code',
            'keywords': (
                'coupon, discount code, promo code, voucher, discount, promo, have a code, '
                'use code, apply code, any discount, any promo, any coupon, sale, offers, '
                'how to get discount, is there a discount, any deals'
            ),
            'response': (
                'We regularly run promotions and discounts! '
                '- Subscribe to our newsletter for exclusive offers '
                '- Follow us on social media for flash sales '
                '- Check the homepage banners for active promotions. '
                'If you have a promo code, enter it at checkout in the Coupon Code field.'
            ),
        },
        {
            'category': 'general', 'priority': 14, 'is_active': True,
            'question': 'Delivery Fee / Free Shipping',
            'keywords': (
                'free delivery, free shipping, minimum order, how much for free delivery, '
                'delivery fee, shipping fee, how much is delivery, delivery cost, shipping cost, '
                'how much to deliver, cost of delivery, what is delivery fee, is delivery free'
            ),
            'response': (
                'Delivery fees vary by location: '
                '- Lagos: starts from 1,500 '
                '- Other States: 2,500 to 4,000. '
                'Enjoy FREE delivery on orders above 20,000 within Lagos! '
                'Your exact delivery fee is shown clearly at checkout.'
            ),
        },
        {
            'category': 'general', 'priority': 10, 'is_active': True,
            'question': 'Slang / Casual Greeting',
            'keywords': (
                'wagwan, how far, howfa, whats good, whats up, what up, wadup, '
                'yooo, yo, sup, wassup, hola, aloha, ahoy, howdy, mate, '
                'how things, how dey, how e be, wetin dey, howdy, whats popping, '
                'howdy, good day, nice day, how una, how you dey, how u dey'
            ),
            'response': (
                'Hey! 👋 What can I do for you today? '
                'I can help with orders, delivery, payments, returns, products, or anything else on the site.'
            ),
        },
        {
            'category': 'general', 'priority': 10, 'is_active': True,
            'question': 'Find Vendor / Last Shop Visited',
            'keywords': (
                'last vendor, last shop, previous shop, earlier shop, '
                'how to find vendor, find a vendor, search vendor, vendor page, '
                'go back to shop, return to shop, back to store, revisit shop, '
                'where is the vendor, vendor link, shop link, my shop link, '
                'how do i go back, how to return to vendor, that german shop, '
                'that clothing vendor, the shop i was on, the store i was looking at'
            ),
            'response': (
                'You can find any vendor from the header — look for the shop link at the top of the page, '
                'or click My shop if you have visited one recently. '
                'You can also search for the shop name in the search bar at the top. '
                'Need help locating a specific vendor? Tell me the name and I will guide you!'
            ),
        },
        {
            'category': 'general', 'priority': 10, 'is_active': True,
            'question': 'Site Navigation Help',
            'keywords': (
                'where is my orders, how do i see orders, where are my orders, '
                'how to find orders, orders page, order history page, '
                'where is wishlist, how do i save items, wishlist page, '
                'where is my cart, how to view cart, cart page, '
                'how to contact, contact page, help page, '
                'how do i track, how do i return, where is the menu, '
                'how to navigate, cant find, lost on site, where is this page, '
                'where can i find, how do i get to, how do i reach, '
                'link to orders, link to wishlist, link to cart'
            ),
            'response': (
                'Here are the main pages on our site:\n'
                '- Orders: /accounts/orders/\n'
                '- Wishlist: /accounts/wishlist/\n'
                '- Cart: /cart/\n'
                '- Contact Us: /contact/\n'
                '- Help/FAQ: /faq/\n'
                '- Profile: /accounts/profile/\n'
                'You can also find these in your account menu at the top right. Need a specific page? Just ask!'
            ),
        },
        {
            'category': 'general', 'priority': 10, 'is_active': True,
            'question': 'Become a Vendor / Sell On Platform',
            'keywords': (
                'become a vendor, sell on your site, sell here, open a shop, '
                'start selling, vendor application, how to sell, register as vendor, '
                'i want to sell, sell my products, list my products, '
                'join as seller, become a seller, merchant, partnership'
            ),
            'response': (
                'We would love to have you as a vendor! '
                'Go to the Become a Vendor page and submit your application. '
                'Our team will review it and get back to you within a few days. '
                ' Selling with us is free to start — you only pay a small commission on sales.'
            ),
        },
        {
            'category': 'general', 'priority': 11, 'is_active': True,
            'question': 'Where is my refund',
            'keywords': (
                'where is my refund, refund status, when will i get refund, '
                'refund not received, money not returned, refund delay, '
                'i want my money back, refund enquiry, refund query, '
                'has my refund been processed, refund processing, refund timeline'
            ),
            'response': (
                'Refunds are processed within 3-7 business days after we receive and inspect your returned item. '
                'The money goes back to your original payment method. '
                'If it has been longer than 7 business days, contact us with your order number and we will chase it up for you.'
            ),
        },
        {
            'category': 'products', 'priority': 12, 'is_active': True,
            'question': 'Product Not As Described',
            'keywords': (
                'not as described, different from picture, looks different, '
                'fake product, counterfeit, not genuine, quality bad, poor quality, '
                'not worth the price, overpriced, cheap quality, bad quality, '
                'misleading, false advertising, not what i expected'
            ),
            'response': (
                'I am sorry the product did not meet your expectations. '
                'Please take clear photos and contact our support team. '
                'We will investigate and arrange a return, exchange, or refund — whichever works best for you. '
                'Your satisfaction matters to us.'
            ),
        },
        {
            'category': 'general', 'priority': 10, 'is_active': True,
            'question': 'Delivery Delay / Courier Issues',
            'keywords': (
                'delivery delay, courier problem, delivery man, dispatch rider, '
                'driver refused, rider refused, could not deliver, delivery failed, '
                'not home, missed delivery, redelivery, re-deliver, '
                'courier issue, logistics problem, delivery guy, dispatch issue'
            ),
            'response': (
                'I am sorry about the delivery trouble. '
                'Please share your order number and a brief description of what happened. '
                'We will contact the courier and arrange a redelivery or alternative solution immediately.'
            ),
        },
        {
            'category': 'account', 'priority': 12, 'is_active': True,
            'question': 'Update Account Details',
            'keywords': (
                'update email, change email, change phone, update phone, '
                'edit profile, change name, update address, change address, '
                'wrong email, wrong phone, incorrect details, update details, '
                'modify account, change account info'
            ),
            'response': (
                'You can update your account details anytime:\n'
                '1. Go to My Account (top right)\n'
                '2. Click Profile Settings\n'
                '3. Edit your name, email, phone, or address\n'
                '4. Save changes\n'
                'Need help? Just ask!'
            ),
        },
        {
            'category': 'general', 'priority': 10, 'is_active': True,
            'question': 'Thank You / Appreciation',
            'keywords': (
                'thank u, tnx, thnx, thanks a lot, thanks so much, thank you very much, '
                'i appreciate, you are the best, great service, wonderful, awesome, '
                'god bless, bless you, well done, good job, nice one, '
                'you guys are amazing, impressive, superb'
            ),
            'response': (
                'You are very welcome! It is great to hear that. '
                'If you need anything else, I am right here. Have a wonderful day! 😊'
            ),
        },
        {
            'category': 'general', 'priority': 10, 'is_active': True,
            'question': 'Complaint Escalation',
            'keywords': (
                'i want to speak to manager, supervisor, escalate, escalation, '
                'complaint department, file a complaint, report a problem, '
                'unresolved, not satisfied, unacceptable, worst service, '
                'never again, terrible experience, Rip-off, scam, '
                'fraudulent, dishonest, lie, lied'
            ),
            'response': (
                'I am truly sorry you feel this way — your feedback is important. '
                'Let me escalate this to a senior team member right away. '
                'Please share your order number and a brief description of the issue, '
                'and a manager will personally review and respond within a few hours.'
            ),
        },
        {
            'category': 'general', 'priority': 10, 'is_active': True,
            'question': 'Affiliate / Bulk Order Inquiry',
            'keywords': (
                'bulk order, wholesale, large order, many items, corporate order, '
                'bulk discount, volume discount, reseller, affiliate program, '
                'business order, event order, party pack, cooperate gift, '
                'staff gift, corporate gift'
            ),
            'response': (
                'For bulk or wholesale orders, please contact our sales team directly at '
                'the email or phone on our Contact page. '
                'We offer custom pricing and faster delivery for large orders. '
                'Tell us what you need and we will put together a quote!'
            ),
        },
        {
            'category': 'general', 'priority': 10, 'is_active': True,
            'question': 'Track Order Without Account',
            'keywords': (
                'track without login, track as guest, guest tracking, '
                'no account track, track order no account, track without account, '
                'i dont have an account, i did not create account, guest order, '
                'order without account, checkout without account'
            ),
            'response': (
                'No worries! You can still track your order even if you checked out as a guest. '
                'Use the Track Order page and enter the order number and the email you used at checkout. '
                'If you need help finding those details, just ask!'
            ),
        },
        {
            'category': 'general', 'priority': 10, 'is_active': True,
            'question': 'Delivery Address Change After Order',
            'keywords': (
                'change address after order, wrong address, incorrect address, '
                'update delivery address, modify address after checkout, '
                'address typo, i typed wrong address, delivery to wrong address, '
                'ship to different address, redirect order'
            ),
            'response': (
                'Address changes depend on whether your order has been dispatched yet. '
                'Message us your order number and the correct address immediately. '
                'If it has not shipped, we will update it for free. '
                'If it is already on the way, the courier may charge a redirection fee.'
            ),
        },
        {
            'category': 'general', 'priority': 10, 'is_active': True,
            'question': 'Return / Exchange Window',
            'keywords': (
                'return window, exchange window, days to return, how long to return, '
                'return period, exchange period, time limit for return, '
                'can i return after 7 days, late return, missed return window, '
                'return expired, exchange expired'
            ),
            'response': (
                'Our standard return and exchange window is 7 days from delivery. '
                'After that, items are considered final sale. '
                'If you have a special situation, message us with your order number and we will see what we can do.'
            ),
        },
        {
            'category': 'products', 'priority': 11, 'is_active': True,
            'question': 'Product Colour / Size Doubt',
            'keywords': (
                'colour chart, color chart, size guide, sizing guide, '
                'which size should i buy, what size am i, size help, '
                'color accuracy, colour accuracy, real color, real colour, '
                'shade difference, looks different in person, size runs small, '
                'size runs large, fits big, fits small, sizing advice'
            ),
            'response': (
                'Check the Size Guide on the product page for exact measurements. '
                'If you are between sizes, we recommend going up for a looser fit or down for a tighter fit. '
                'Colours may vary slightly due to screen settings, but we do our best to keep them true to life. '
                'Still unsure? Send us your height and weight and we will pick the right size for you!'
            ),
        },
        {
            'category': 'payment', 'priority': 12, 'is_active': True,
            'question': 'Paystack / Card Errors',
            'keywords': (
                'paystack error, card error, card not working, card declined, '
                'otp not received, otp failed, 3d secure failed, '
                'bank says transaction successful but no order, '
                'paystack timeout, payment timeout, checkout stuck, '
                'cannot complete payment, payment not completing, gateway error'
            ),
            'response': (
                'Payment issues can be frustrating. Here is what to try:\n'
                '1. Refresh the page and try again\n'
                '2. Use a different card or bank app\n'
                '3. Switch to Bank Transfer or Pay on Delivery if available\n'
                '4. If you were charged but got no confirmation, send us your transaction reference and we will verify it immediately.'
            ),
        },
        {
            'category': 'orders', 'priority': 12, 'is_active': True,
            'question': 'Partial Delivery / Missing Items',
            'keywords': (
                'partial delivery, missing item, did not receive everything, '
                'one item missing, left out, forgot an item, package incomplete, '
                'only one item arrived, rest of my order, where is the rest, '
                'missing product, not all items, incomplete order'
            ),
            'response': (
                'I am sorry your order was not complete. '
                'Please take a photo of everything you received and send it to us. '
                'We will ship the missing items right away at no extra cost, or issue a refund for what is missing.'
            ),
        },
        {
            'category': 'general', 'priority': 10, 'is_active': True,
            'question': 'Referral / Reward Program',
            'keywords': (
                'referral, refer a friend, reward program, loyalty points, '
                'earn points, discount for friends, invite friends, '
                'referral code, referral bonus, reward points, '
                'loyalty program, vip program, membership'
            ),
            'response': (
                'We appreciate your loyalty! '
                'Check your account dashboard for any available referral or reward programs. '
                'You can also follow our newsletter and social media for exclusive member-only deals.'
            ),
        },
        {
            'category': 'general', 'priority': 10, 'is_active': True,
            'question': 'Website Not Working / Bug Report',
            'keywords': (
                'website not working, site is down, page not loading, '
                'error page, bug, glitch, broken link, cant checkout, '
                'app not working, site crashed, loading forever, '
                'white screen, blank page, something is wrong'
            ),
            'response': (
                'Sorry about that! Please tell us which page or feature is giving trouble, '
                'and what device/browser you are using. '
                'We will fix it as soon as possible. '
                'In the meantime, try refreshing the page or clearing your browser cache.'
            ),
        },
    ]

    for rule in defaults:
        rule['audience'] = 'all' if rule['category'] == 'general' else 'customer'
        ChatAutoReply.objects.update_or_create(question=rule['question'], defaults=rule)


def _vendor_onboarding_store(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return None

    from stores.models import Store, StoreStatus

    return (
        Store.objects
        .filter(owner=user)
        .exclude(status=StoreStatus.ACTIVE)
        .order_by('-created_at', '-pk')
        .first()
    )


def _vendor_onboarding_reply(store):
    from django.urls import reverse
    from stores.models import StoreStatus

    application_url = reverse('stores_vendor:application')
    if store.status == StoreStatus.DRAFT:
        return (
            f"Your shop, {store.name}, is still a draft and has not been submitted "
            "for review. Complete the required details, then submit the application "
            f"so the team can review it. [Continue your shop application]({application_url})"
        )
    if store.status == StoreStatus.SUBMITTED:
        return (
            f"Your shop, {store.name}, has been submitted and is waiting for review. "
            f"[Check your application status]({application_url})"
        )
    if store.status == StoreStatus.VERIFICATION_FAILED:
        return (
            f"Your shop, {store.name}, needs corrected payout details before it can "
            "continue. [Review your payout setup]("
            f"{reverse('stores_vendor:payout')})"
        )
    if store.status in (StoreStatus.APPROVED, StoreStatus.PAYOUT_SETUP_PENDING):
        return (
            f"Your shop, {store.name}, still needs payout setup before it can go live. "
            f"[Complete payout setup]({reverse('stores_vendor:payout')})"
        )
    if store.status == StoreStatus.SUSPENDED:
        return (
            f"Your shop, {store.name}, is suspended. Contact support from the "
            "[support page](/contact/) to ask about the next steps."
        )
    return f"Your shop, {store.name}, is currently {store.get_status_display()}."


def _create_gem_reply(conv, request, message):
    from core.models import ChatMessage

    return ChatMessage.objects.create(
        conversation=conv,
        sender_type='admin',
        sender_name='GEM',
        assistant_mode=_chat_audience(request),
        message=message,
        is_read=True,
    )


def _send_welcome_message(conv, request=None):
    """Send an instant welcome/acknowledgment message at the start of every new conversation."""
    from core.models import ChatMessage

    name = conv.display_name
    audience = _chat_audience(request)
    applicant_store = _vendor_onboarding_store(getattr(request, 'user', None))
    if audience == 'admin':
        mode_hint = (
            'Vendor or Customer'
            if _admin_has_vendor_access(getattr(request, 'user', None))
            else 'Customer'
        )
        greeting = (
            f"Hey {name}! 👋 I'm GEM, your Olid Stores admin assistant. "
            "I can help you navigate platform management and review admin workflows."
        )
        tips = (
            "\n\nAsk me about:\n"
            "• Reviewing shops, orders, and customer accounts\n"
            "• Managing products, categories, and platform content\n"
            "• Payments, delivery settings, and analytics\n"
            "• Support conversations and platform workflows\n\n"
            f"Use the Admin Dashboard to open platform tools. You can switch to {mode_hint} "
            "mode above to get help from that perspective."
        )
    elif audience == 'vendor':
        greeting = (
            f"Hey {name}! 👋 I'm GEM, your Olid Stores vendor assistant. "
            "I can help you manage your shop and find the right vendor tools."
        )
        tips = (
            "\n\nAsk me about:\n"
            "• Adding products and organising categories\n"
            "• Your order count and orders needing action\n"
            "• Product totals and which items are low on stock\n"
            "• Customer payment records\n"
            "• Shop applications, product visibility, and shop policies\n"
            "• Shop branding and delivery coverage\n"
            "• Setting delivery prices and shop details\n"
            "• Payout setup, payment history, and approval\n\n"
            "You can also ask general shopping, checkout, payment, and returns questions.\n\n"
            "Your Vendor Dashboard is at [Vendor Dashboard](/vendor/). What would you like help with?"
        )
        if applicant_store:
            tips += "\n\n" + _vendor_onboarding_reply(applicant_store)
    else:
        greeting = (
            f"Hey {name}! 👋 I'm GEM, your Olid Stores assistant. "
            "I can help with shopping, orders, delivery, payments, and returns."
        )
        tips = (
            "\n\nAsk me about:\n"
            "• Finding shops and products\n"
            "• Adding items to your cart and checking out\n"
            "• Tracking your orders and delivery\n"
            "• Payments, returns, and account help\n\n"
            "If I can't answer confidently, I'll let you know and send your question "
            "to the support team for review. What's up?"
        )
    ChatMessage.objects.create(
        conversation=conv,
        sender_type='admin',
        assistant_mode=audience,
        sender_name='GEM',
        message=greeting + tips,
        is_read=True,
    )


# ── Account-specific intents (real data, scoped to the logged-in user) ─────────

_ACCOUNT_LOGIN_PROMPT = (
    "To check your orders and payments I need you to be logged in first. "
    "Please sign in at the top right of any page (or tap the account icon on mobile), "
    "then come back and ask me again — I'll pull up your real order and payment details."
)

# Ordered: order-status first, then payment timing/status, then payment history.
_ACCOUNT_ORDER_PATTERNS = [
    r'\bwhere\s+is\s+my\s+order\b', r'\bwhere\s+are\s+my\s+orders?\b',
    r'\bwhere\s+my\s+order\b', r'\bwhere\s+is\s+my\s+package\b',
    r'\bmy\s+order\b', r'\bmy\s+orders\b', r'\border\s+status\b',
    r'\btrack\s+(my\s+)?order\b', r'\border\s+tracking\b',
    r'\bhas\s+my\s+order\s+shipped\b', r'\bdid\s+my\s+order\s+ship\b',
    r'\bis\s+my\s+order\s+shipped\b', r'\bmy\s+order.*shipped\b',
    r'\bmy\s+order.*delivered\b', r'\border.*shipped\b', r'\border.*delivered\b',
    r'\border\s+not\s+received\b', r'\border\s+taking\s+too\s+long\b',
    r'\bwhen\s+will\s+(my\s+)?order\b', r'\bwhen\s+will\s+(my\s+)?package\s+arrive\b',
    r'\border\s+#?\d+\b', r'\border\s+number\b', r'\border\s+update\b',
    r'\border\s+history\b', r'\border.*status\b',
]
_ACCOUNT_PAYMENT_STATUS_PATTERNS = [
    r'\bwhen\s+am\s+i\s+expecting\s+my\s+payment\b',
    r'\bwhen\s+will\s+(my\s+)?payment\b',
    r'\bwhen\s+will\s+i\s+get\s+(my\s+)?payment\b',
    r'\bwhen\s+will\s+i\s+be\s+(refunded|paid)\b',
    r'\bpayment\s+timing\b', r'\bpayment\s+status\b',
    r'\bpayment\s+for\s+order\b',
    r'\bwhen\s+is\s+(my\s+)?payment\b', r'\bwhen\s+is\s+(my\s+)?refund\b',
    r'\brefund\s+status\b', r'\bwhen\s+will\s+(the\s+)?refund\b',
    r'\bpayment\s+processed\b',
    r'\bpayment\b.{0,30}\bwent\s+through\b',
    r'\bstatus\s+of\s+(?:my\s+)?refund\b',
    r'\bis\s+(my\s+)?payment\s+(done|confirmed|successful|complete)\b',
]
_ACCOUNT_PAYMENT_HISTORY_PATTERNS = [
    r'\bwhere\s+can\s+i\s+see\s+my\s+previous\s+payment',
    r'\bwhere\s+can\s+i\s+see\s+my\s+(payment|payments)\b',
    r'\bpayment\s+history\b', r'\bprevious\s+payment\b',
    r'\bmy\s+payment\s+history\b', r'\bmy\s+payments\b',
    r'\bpast\s+(payment|payments)\b',
    r'\bshow\s+me\s+my\s+(payment|payments)\b',
    r'\blist\s+my\s+(payment|payments)\b',
    r'\bview\s+my\s+(payment|payments)\b',
    r'\bmy\s+payment\s+receipt\b', r'\bmy\s+payment\s+records\b',
]


def _classify_account_intent(text):
    """Return 'order_status', 'payment_status', 'payment_history' or None."""
    import re
    t = (text or '').lower().strip()
    if not t:
        return None
    for p in _ACCOUNT_ORDER_PATTERNS:
        if re.search(p, t):
            return 'order_status'
    for p in _ACCOUNT_PAYMENT_STATUS_PATTERNS:
        if re.search(p, t):
            return 'payment_status'
    for p in _ACCOUNT_PAYMENT_HISTORY_PATTERNS:
        if re.search(p, t):
            return 'payment_history'
    return None


def _latest_transaction(order):
    from orders.models import PaymentTransaction
    try:
        return PaymentTransaction.objects.filter(order=order).order_by('-created_at').first()
    except Exception:
        return None


def _format_order_line(order):
    placed = order.created_at.strftime('%b %d, %Y')
    parts = ["\u2022 Order #%s \u2014 %s (placed %s)" % (order.number, order.get_status_display(), placed)]
    if order.tracking_number:
        parts.append("  Tracking: %s" % order.tracking_number)
    pt = _latest_transaction(order)
    if pt:
        method = pt.payment_method or 'bank'
        parts.append("  Payment: %s %s via %s \u2014 status %s"
                     % (pt.amount, pt.currency, method, pt.status or 'pending'))
    elif order.payment_method == 'pay_on_delivery':
        parts.append("  Payment: Pay on Delivery (cash on delivery) \u2014 awaiting fulfillment")
    elif order.payment_method == 'manual':
        parts.append("  Payment: Bank transfer \u2014 awaiting confirmation")
    elif order.payment_method:
        parts.append("  Payment: %s \u2014 status pending" % order.payment_method)
    return '\n'.join(parts)


def _format_account_answer(user, intent, customer_text):
    """Build a real-data reply for an account intent. Never reads another user's data."""
    import re
    from orders.models import Order, PaymentTransaction

    # IMPORTANT: always scoped to `user` — never a guest, never another customer.
    recent = list(Order.objects.filter(user=user, is_deleted=False).order_by('-created_at')[:10])

    if intent == 'order_status':
        if not recent:
            return ("I don't see any orders under your account yet. Once you place one, "
                    "come back and ask me and I'll tell you its exact status and tracking!")
        token = None
        m = re.search(r'order\s+#?([A-Za-z0-9\-]+)', customer_text, re.IGNORECASE)
        if m:
            token = m.group(1)
        specific = None
        if token:
            for o in recent:
                if o.number and (token.lower() == o.number.lower()
                                 or token.lower() in o.number.lower()):
                    specific = o
                    break
        if specific:
            return (_format_order_line(specific)
                    + "\n\nWant to see your full order history? Just ask 'where are my orders'.")
        lines = ["Here are your %d most recent order(s):" % len(recent)]
        for o in recent:
            lines.append(_format_order_line(o))
        lines.append("\nReply with the order number (e.g. #EST-2026-0001) and I'll show tracking details.")
        return '\n'.join(lines)

    if intent == 'payment_status':
        if not recent:
            return "I don't see any orders or payments under your account yet."
        lines = ["Here's the payment status for your recent order(s):"]
        for o in recent:
            line = "  \u2022 Order #%s: " % o.number
            pt = _latest_transaction(o)
            if pt:
                line += "%s %s via %s \u2014 %s" % (
                    pt.amount, pt.currency, pt.payment_method or 'bank', pt.status or 'pending')
            elif o.payment_method == 'pay_on_delivery':
                line += "Pay on Delivery (cash on delivery) \u2014 no online payment recorded yet"
            elif o.payment_method == 'manual':
                line += "Bank transfer \u2014 awaiting confirmation"
            else:
                line += "payment method: %s \u2014 status pending" % (o.payment_method or 'unknown')
            lines.append(line)
        lines.append("\nRefunds (if any) are processed within 3-7 business days to your original "
                     "payment method. Need details on a specific order? Share the order number.")
        return '\n'.join(lines)

    if intent == 'payment_history':
        payments = list(PaymentTransaction.objects.filter(order__user=user).order_by('-created_at')[:10])
        if not payments:
            return ("I don't see any recorded payments under your account yet. "
                    "Payments appear here once an order is paid. Need help? Ask 'payment status'.")
        lines = ["You have %d payment record(s):" % len(payments)]
        for pt in payments:
            onum = pt.order.number if pt.order_id else 'N/A'
            amt = ("%s %s" % (pt.amount, pt.currency)) if pt.amount else 'N/A'
            when = pt.created_at.strftime('%b %d, %Y')
            lines.append("\u2022 %s \u2014 %s via %s \u2014 status %s (ref %s, order #%s)"
                         % (when, amt, pt.payment_method or 'bank', pt.status or 'pending', pt.reference, onum))
        return '\n'.join(lines)

    return None


def _handle_admin_query(user, customer_text):
    """Admin-only platform overview answers. Returns a reply string or None."""
    import re
    t = (customer_text or '').lower().strip()
    if not t:
        return None

    from django.contrib.auth import get_user_model
    from stores.models import Store
    from products.models import Product
    from orders.models import Order
    from django.db.models import Sum

    # Vendors
    if any(k in t for k in ['vendor', 'shop']):
        total = Store.objects.count()
        active = Store.objects.filter(status='active').count()
        pending = Store.objects.filter(status='submitted').count()
        suspended = Store.objects.filter(status='suspended').count()
        failed = Store.objects.filter(status='verification_failed').count()
        return ("Platform vendors:\n"
                "  • Total vendors: %d\n"
                "  • Active: %d\n"
                "  • Pending approval: %d\n"
                "  • Suspended: %d\n"
                "  • Verification failed: %d\n"
                "\nManage them at /platform/admin/stores/" % (total, active, pending, suspended, failed))

    # Customers
    if 'customer' in t:
        from users.models import CustomUser
        total = CustomUser.objects.filter(role='customer').count()
        return "There are %d registered customers on the platform." % total

    # Orders
    if 'order' in t:
        total = Order.objects.count()
        pending = Order.objects.filter(status='Pending').count()
        completed = Order.objects.filter(status='Completed').count()
        delivered = Order.objects.filter(status='Delivered').count()
        return ("Orders overview:\n"
                "  • Total orders: %d\n"
                "  • Pending: %d\n"
                "  • Completed: %d\n"
                "  • Delivered: %d" % (total, pending, completed, delivered))

    # Revenue
    if any(k in t for k in ['revenue', 'sales', 'money', 'earning']):
        total = Order.objects.filter(status__in=['Delivered', 'Shipped', 'Processing']).aggregate(s=Sum('total'))['s'] or 0
        return "Total revenue (delivered/shipped/processing orders): ₦%s" % format(total, ',.2f')

    # Products / stock
    if any(k in t for k in ['product', 'stock', 'inventory']):
        total = Product.objects.count()
        active = Product.objects.filter(is_editable=True).count()
        low = Product.objects.filter(stock__lte=5, stock__gt=0).count()
        out = Product.objects.filter(stock=0).count()
        return ("Products:\n"
                "  • Total: %d\n"
                "  • Active: %d\n"
                "  • Low stock (≤5): %d\n"
                "  • Out of stock: %d" % (total, active, low, out))

    # Greetings / small talk
    if any(k in t for k in ['hello', 'hi', 'hey', 'how are you', 'good morning', 'good afternoon', 'good evening']):
        return ("Hello! I'm the Olid Stores assistant. I can help with:\n"
                "  • Platform stats (vendors, customers, orders, revenue, stock)\n"
                "  • Your own orders and payments\n"
                "  • Returns, delivery, payments, and products\n"
                "  • Navigating the site\n"
                "Just ask me anything!")

    # Help
    if any(k in t for k in ['help', 'what can you', 'what do you', 'capabilities']):
        return ("I can answer questions about the platform (vendors, customers, orders, "
                "revenue, stock), your own orders and payments, returns, delivery, and "
                "general site help. Try asking: 'how many vendors do we have?', "
                "'pending orders', 'revenue', 'low stock', or 'where are my orders?'.")

    return None


def _handle_general_query(customer_text, request):
    """General-purpose, no-auth answers: date, account creation, password reset, etc."""
    import re
    from datetime import datetime
    t = (customer_text or '').lower().strip()
    if not t:
        return None

    # Shipping / delivery areas
    if any(k in t for k in ['deliver to', 'delivery area', 'ship to', 'do you ship', 'my area', 'my state', 'my city', 'my location']):
        return ("Delivery coverage and cost depend on the shop and destination. Select the shop, "
                "then enter your state and LGA at checkout to confirm availability and see the quote. "
                "If your location is not offered, contact the shop before ordering.")

    # Order tracking
    if any(k in t for k in ['track', 'tracking', 'where is my order', 'order status', 'order update']):
        return ("Sign in and open [My orders](/accounts/orders/) to review the latest status and "
                "any tracking details available for your order.")

    # Cancel / change order
    if any(k in t for k in ['cancel', 'modify order', 'edit order', 'change order']):
        return ("Open [My orders](/accounts/orders/) and use Cancel or another change action if it is "
                "available for that order. If no action is shown, contact support with your order number.")

    # Refunds
    if any(k in t for k in ['refund status', 'when refund', 'refund time', 'money back']):
        return ("Refund timing depends on the payment method and current policy. Review the "
                "[Returns policy](/returns/) or contact support with your order number.")

    # Discounts / coupons
    if any(k in t for k in ['discount', 'coupon', 'promo', 'voucher', 'code', 'offer']):
        return ("If a promotion or coupon is available, its terms will be shown on the offer or "
                "at checkout. Review those details before placing your order.")

    # Product availability / stock
    if any(k in t for k in ['in stock', 'available', 'out of stock', 'when back', 'restock']):
        return ("Check the availability shown on the product page. If the item is unavailable, "
                "contact the shop to ask whether it may become available again.")

    # Size / measurements
    if any(k in t for k in ['size', 'measurement', 'fit', 'sizing']):
        return ("Check the product page for the options and measurements that vendor provides. "
                "If you are unsure about a fit or option, contact the shop before ordering.")

    # Wholesale / bulk
    if any(k in t for k in ['wholesale', 'bulk', 'large order', 'resell', 'reseller']):
        return ("For bulk or wholesale orders, please contact the vendor directly via their shop contact "
                "page, or reach out to our support team for assistance.")

    # Business hours
    if any(k in t for k in ['business hours', 'opening hours', 'open time', 'when open', 'working hours']):
        return ("I don't have confirmed support hours to share. Leave your question here or use "
                "[Contact](/contact/) and the team can follow up.")

    # Greetings / small talk
    import re as _re2
    greeting_hit = (
        'hello' in t or 'how are you' in t or 'how are u' in t or 'how you doing' in t
        or 'good morning' in t or 'good afternoon' in t or 'good evening' in t or 'how far' in t
        or bool(_re2.search(r'\bhi\b', t)) or bool(_re2.search(r'\bhey\b', t))
    )
    if greeting_hit:
        return ("Hello! I'm GEM, the Olid Stores assistant. I can help with orders, delivery, payments, "
                "returns, products, account creation, and site navigation. Just ask me anything!")

    # Today's date / time
    if any(k in t for k in ['today', "today's date", 'what date', 'current date', 'what day', 'what time', 'date today']):
        now = datetime.now()
        return ("Today is %s." % now.strftime('%A, %B %d, %Y') +
                " The current time is %s." % now.strftime('%I:%M %p'))

    # Account creation
    if any(k in t for k in ['create account', 'create an account', 'sign up', 'signup', 'register', 'open account', 'new account', 'how to join', 'join olid']):
        return ("Create an account at [Sign up](/accounts/signup/) and follow the form. "
                "Checkout requires you to be signed in.")

    # Password reset / forgot password
    if any(k in t for k in ['forgot password', 'reset password', 'lost password', 'change password', 'recover account', 'forgot my password']):
        return ("Start account recovery at [Password reset](/accounts/password-reset/) and follow "
                "the identity-check steps shown there. If you are signed in, use "
                "[Change password](/accounts/password/change/).")

    # How to use the site / navigation
    if any(k in t for k in ['how to use', 'how do i use', 'navigate', 'where is', 'where can i find', 'how to find']):
        return ("You can browse products from the Home or Marketplace pages. Use the search bar "
                "to find items, click a product to view details, and add to cart. "
                "Your account menu (top right) has Orders, Wishlist, Profile, and more. "
                "Vendors manage their shop from the Vendor Dashboard.")

    # Login
    if any(k in t for k in ['log in', 'login', 'sign in', 'signin', 'how to access', 'access my account']):
        return ("Open [Sign in](/accounts/login/) and enter your account details. If you cannot "
                "remember your password, start recovery at [Password reset](/accounts/password-reset/).")

    # Become a vendor
    if any(k in t for k in ['become a vendor', 'sell on', 'sell with', 'open a shop', 'vendor account', 'start selling', 'register as vendor', 'join as vendor']):
        return ("To become a vendor, click 'Sign Up', choose 'I want to sell', and fill in your "
                "shop name, contact details, delivery base, and payout details. Your shop will be "
                "reviewed before it goes live. Once approved, you can manage products, orders, "
                "and messages from your Vendor Dashboard.")

    # How the site works
    if any(k in t for k in ['how does this work', 'how does this site work', 'how does the site work', 'what is olid', 'about olid', 'what is this site', 'how it works', 'explain']):
        return ("Olid Stores is a marketplace where shops list products for customers. Browse the "
                "[Shops](/stores/shops/) or [Catalog](/stores/catalog/), add items to your [Cart](/cart/), "
                "then review the delivery and payment options actually shown at checkout.")

    # Privacy guard — never leak private data
    if any(k in t for k in ['admin password', 'other user', 'other vendor', 'vendor list', 'all vendors', 'customer list', 'user data', 'private info', 'confidential']):
        return ("I can't share private information about other users, vendors, or admins. "
                "I can only help with your own account and public store information. "
                "Is there something about your own account I can help with?")

    # Contact / support
    if any(k in t for k in ['contact', 'support', 'help desk', 'customer service', 'reach you']):
        return ("You can leave your question in this chat or use the [Contact page](/contact/) "
                "to reach the support team.")

    # Delivery info
    if any(k in t for k in ['delivery', 'shipping', 'how long', 'delivery time', 'when will my order']):
        return ("Delivery timing and charges depend on the shop and destination. Check the estimate "
                "and quote shown at checkout, then use [My orders](/accounts/orders/) for order updates.")

    # Returns
    if any(k in t for k in ['return', 'refund', 'exchange', 'damaged']):
        return ("Return and refund eligibility depends on the current policy and the order. Review "
                "the [Returns policy](/returns/) and contact support with your order number for help.")

    # Payments
    if any(k in t for k in ['payment', 'pay', 'paystack', 'bank transfer', 'cash on delivery']):
        return ("Payment options can vary by order. Choose only from the methods shown at checkout, "
                "and never share your PIN, password, or one-time code in chat.")

    return None


def _chat_audience(request):
    """Return the signed-in user's selected, authorized chat context."""
    user = getattr(request, 'user', None)
    role = get_chat_role(user)
    if role is None:
        return 'customer'
    if role == 'admin':
        headers = getattr(request, 'headers', {})
        requested_mode = (
            getattr(request, 'chat_assistant_mode', None)
            or headers.get('X-Chat-Mode', '')
        ).strip().lower()
        if requested_mode == 'customer':
            return 'customer'
        if requested_mode == 'vendor' and _admin_has_vendor_access(user):
            return 'vendor'
        return 'admin'
    if role == 'customer' and _vendor_onboarding_store(user):
        return 'vendor'
    return role


def _admin_has_vendor_access(user):
    memberships = getattr(user, 'store_memberships', None)
    if memberships is not None and memberships.exists():
        return True
    return _vendor_onboarding_store(user) is not None


def _chat_store_context(request, conversation, audience):
    """Use a vendor's own shop for AI context, not an unrelated public shop."""
    conversation_store = getattr(conversation, 'store', None)
    if audience != 'vendor':
        return conversation_store

    user = getattr(request, 'user', None)
    memberships = getattr(user, 'store_memberships', None)
    if memberships is None:
        return _vendor_onboarding_store(user)

    selected_store = getattr(request, 'store', None)
    if selected_store and memberships.filter(store=selected_store).exists():
        return selected_store
    if conversation_store and memberships.filter(store=conversation_store).exists():
        return conversation_store

    membership = memberships.select_related('store').first()
    return membership.store if membership else _vendor_onboarding_store(user)


def _handle_vendor_faq_query(customer_text, request):
    """Answer curated vendor how-to questions only for vendor accounts."""
    user = getattr(request, 'user', None)
    if not (user and getattr(user, 'is_authenticated', False)):
        return None
    if _chat_audience(request) != 'vendor':
        return None

    from core.vendor_faq import answer_vendor_faq

    return answer_vendor_faq(customer_text)


def _handle_admin_faq_query(customer_text, request):
    user = getattr(request, 'user', None)
    if not (user and getattr(user, 'is_authenticated', False)):
        return None
    if get_chat_role(user) != 'admin' or _chat_audience(request) != 'admin':
        return None

    from core.admin_faq import answer_admin_faq

    return answer_admin_faq(customer_text)


def _handle_vendor_account_query(customer_text, request):
    """Answer vendor inventory, order, payment, and onboarding questions from their own shop data."""
    import re

    user = getattr(request, 'user', None)
    if not (user and getattr(user, 'is_authenticated', False)):
        return None

    text = (customer_text or '').lower().strip()
    if not text or _chat_audience(request) != 'vendor':
        return None

    memberships = list(
        user.store_memberships
        .select_related('store')
        .order_by('store_id')
    )
    stores = [membership.store for membership in memberships]
    onboarding_store = _vendor_onboarding_store(user)

    onboarding_question = any(phrase in text for phrase in (
        'application', 'approval', 'approved', 'submit', 'submitted',
        'shop status', 'shop active', 'go live',
    ))
    order_question = (
        bool(re.search(r'\borders?\b', text))
        and any(phrase in text for phrase in (
            'any', 'have', 'my', 'customer', 'shop', 'pending', 'waiting',
            'to do', 'need', 'received', 'how many', 'count', 'process',
            'fulfil', 'fulfill',
        ))
        and not any(phrase in text for phrase in (
            'where can i see', 'where are', 'find my', 'go to',
        ))
    )
    payment_question = bool(re.search(r'\b(?:payments?|paid|money|earnings)\b', text)) and (
        bool(re.search(
            r'\b(?:any|have|received|made|recorded|successful|pending|how much)\b'
            r'.{0,40}\b(?:payments?|paid|money|earnings)\b',
            text,
        ))
        or bool(re.search(
            r'\b(?:customers?|buyers?)\b.{0,40}\b(?:made|make|paid|pay|payments?)\b',
            text,
        ))
        or bool(re.search(
            r'\b(?:payments?|paid|money)\b.{0,40}\b(?:from customers?|received|made)\b',
            text,
        ))
        or 'payment status' in text
        or 'payment history' in text
    )
    low_stock_question = bool(re.search(
        r'\b(?:low stock|out of stock|running low|stock running low)\b',
        text,
    ))
    product_count_question = (
        bool(re.search(r'\b(?:products?|items?)\b', text))
        and bool(re.search(r'\b(?:how many|count|number of|do i have|have i got)\b', text))
    )
    wants_vendor_data = (
        order_question or payment_question or low_stock_question or product_count_question
    )

    if onboarding_store and (onboarding_question or (wants_vendor_data and not stores)):
        return _vendor_onboarding_reply(onboarding_store)

    if onboarding_question:
        if stores:
            return '\n\n'.join(
                _vendor_onboarding_reply(store)
                for store in stores
                if store.status != 'active'
            ) or '\n'.join(
                f"Your shop, {store.name}, is {store.get_status_display()}."
                for store in stores
            )
        return None

    if not stores or not wants_vendor_data:
        return None

    from django.db.models import F, Sum
    from orders.models import Order, PaymentTransaction
    from products.models import Product
    from django.urls import reverse

    store_ids = [store.pk for store in stores]
    replies = []

    if order_question:
        orders = Order.objects.filter(store_id__in=store_ids)
        actionable = orders.filter(status__in=('Pending', 'Processing'))
        total_orders = orders.count()
        action_count = actionable.count()
        if action_count:
            lines = [
                f"Your shop has {total_orders} customer order(s); "
                f"{action_count} need attention (Pending or Processing):"
            ]
            for order in actionable.select_related('store').order_by('-created_at')[:5]:
                number = order.number or str(order.pk)
                lines.append(
                    f"• Order #{number} from {order.full_name} — {order.status}, "
                    f"₦{order.total:,.2f} ({order.store.name})"
                )
            if action_count > 5:
                lines.append(f"There are {action_count - 5} more orders needing attention.")
        elif total_orders:
            lines = [
                f"Your shop has {total_orders} customer order(s), and none are currently "
                "waiting for action."
            ]
        else:
            lines = ["Your shop has no customer orders yet."]
        lines.append(f"[Review your shop orders]({reverse('stores_vendor:orders')})")
        replies.append('\n'.join(lines))

    if payment_question:
        transactions = PaymentTransaction.objects.filter(store_id__in=store_ids)
        successful = transactions.filter(status='success')
        currency_totals = successful.values('currency').annotate(
            amount=Sum('amount'),
        ).order_by('currency')
        total_successful = successful.count()
        if total_successful:
            amounts = ', '.join(
                f"{row['currency']} {row['amount']:,.2f}"
                for row in currency_totals
                if row['amount'] is not None
            )
            amount_text = f", totalling {amounts}" if amounts else ''
            payment_reply = (
                f"I can see {total_successful} successful payment transaction(s) "
                f"recorded for your shop{amount_text}."
            )
        else:
            payment_reply = "I don't see any successful payment transactions recorded for your shop yet."
        pending_count = transactions.exclude(status='success').count()
        if pending_count:
            payment_reply += f" There are also {pending_count} transaction(s) not marked successful."
        payment_reply += (
            f"\n[Open your payment history]({reverse('stores_vendor:payments')})"
        )
        replies.append(payment_reply)

    if product_count_question:
        products = Product.objects.filter(store_id__in=store_ids)
        replies.append(
            f"Your shop has {products.count()} product(s). "
            f"[View your products]({reverse('stores_vendor:products')})"
        )

    if low_stock_question:
        low_stock = (
            Product.objects
            .filter(store_id__in=store_ids, stock__lte=F('reorder_level'))
            .select_related('store')
            .order_by('store__name', 'name')
        )
        low_stock_count = low_stock.count()
        if low_stock_count:
            lines = [
                f"{low_stock_count} product(s) are at or below their reorder level "
                "(including out-of-stock products):"
            ]
            for product in low_stock[:8]:
                lines.append(
                    f"• {product.name} ({product.store.name}): {product.stock} left "
                    f"(reorder level {product.reorder_level})"
                )
            if low_stock_count > 8:
                lines.append(f"{low_stock_count - 8} more products are low.")
        else:
            lines = ["None of your products are currently at or below their reorder level."]
        lines.append(f"[Manage your products]({reverse('stores_vendor:products')})")
        replies.append('\n'.join(lines))

    return '\n\n'.join(replies) if replies else None


def _handle_customer_faq_query(customer_text):
    """Answer general shopping questions without intercepting live account lookups."""
    if _classify_account_intent(customer_text) is not None:
        return None

    from core.customer_faq import answer_customer_faq

    return answer_customer_faq(customer_text)


def _handle_vendor_payout_setup_query(customer_text, request):
    """Explain vendor payout setup to non-vendors without exposing vendor guidance."""
    import re

    audience = _chat_audience(request)
    if audience == 'vendor':
        return None

    text = (customer_text or '').lower()
    asks_about_setup = re.search(
        r'\b(?:setup|set up|configured|complete|completion|status|ready)\b',
        text,
    )
    if 'payout' not in text or not asks_about_setup:
        return None

    user = getattr(request, 'user', None)
    if get_chat_role(user) == 'admin' and audience == 'admin':
        if _admin_has_vendor_access(user):
            return (
                'Payout setup instructions are specific to your shop. Switch to Vendor '
                'mode above to get vendor guidance for your account.'
            )
        return (
            'Payout setup is linked to a vendor shop, and this admin account is not '
            'linked to one. You can review platform shops from '
            '[Shop Management](/admin-dashboard/management/).'
        )

    return (
        "Payout setup is for vendors receiving earnings from their shop sales, not for "
        "customer payments. If you mean a refund for an order, ask me about your refund "
        "status while signed in, or contact [support](/contact/)."
    )


def _handle_role_help_query(customer_text, request):
    """Answer role, account-status, and vendor-console questions."""
    import re

    text = (customer_text or '').lower()
    if not text:
        return None

    role_question = any(phrase in text for phrase in (
        'who am i',
        'what role am i',
        'what is my role',
        'my user role',
        'account role',
        'am i a customer',
        'am i a vendor',
        'am i an admin',
        'am i admin',
    ))
    status_question = bool(re.search(
        r'\b(?:account|admin|administrator|vendor|customer|shop)\b.*\b'
        r'(?:active|inactive|status|enabled|disabled)\b'
        r'|\b(?:active|inactive|status|enabled|disabled)\b.*\b'
        r'(?:account|admin|administrator|vendor|customer|shop)\b'
        r'|\bam i active\b',
        text,
    ))
    if role_question or status_question:
        user = getattr(request, 'user', None)
        if not (user and getattr(user, 'is_authenticated', False)):
            return "You're browsing as a guest right now. Sign in and ask again so I can identify your role or account status."

        audience = _chat_audience(request)
        account_role = get_chat_role(user) or 'customer'
        display_name = user.get_full_name().strip() or user.get_username()
        account_status = 'active' if user.is_active else 'inactive'

        requested_role = None
        if re.search(r'\b(?:admin|administrator)\b', text):
            requested_role = 'admin'
        elif re.search(r'\bvendor\b', text):
            requested_role = 'vendor'
        elif re.search(r'\bcustomer\b', text):
            requested_role = 'customer'

        if requested_role == 'vendor' or (audience == 'vendor' and (
            'shop' in text or 'vendor' in text
        )):
            memberships = user.store_memberships.select_related('store').order_by('store__name')
            stores = [membership.store for membership in memberships]
            if stores:
                shop_statuses = ', '.join(
                    f'{store.name}: {store.get_status_display()}'
                    for store in stores
                )
                vendor_status = f' Your shop status is {shop_statuses}.'
            else:
                vendor_status = ''
            onboarding_store = _vendor_onboarding_store(user)
            if onboarding_store and not stores:
                role_status = (
                    " You're a vendor applicant; dashboard access is not enabled yet. "
                    f"{_vendor_onboarding_reply(onboarding_store)}"
                )
            elif stores:
                role_status = f' Vendor access is linked to this account.{vendor_status}'
            else:
                role_status = ' No vendor shop membership is linked to this account.'
        elif requested_role == 'admin':
            role_status = (
                ' Admin access is enabled for this account.'
                if account_role == 'admin'
                else f' This account currently has {account_role} access, not admin access.'
            )
        elif requested_role == 'customer':
            role_status = ' Customer shopping is available for this account.'
        elif audience == 'vendor' and not user.store_memberships.exists():
            onboarding_store = _vendor_onboarding_store(user)
            role_status = (
                f" You're a vendor applicant. {_vendor_onboarding_reply(onboarding_store)}"
                if onboarding_store else ''
            )
        else:
            role_status = ''

        if role_question:
            mode_status = (
                f' The assistant is currently in {audience} mode.'
                if account_role == 'admin' and audience != account_role else ''
            )
            return (
                f"You're signed in as {display_name}. Your account role is {account_role}. "
                f"Your Olid Stores account is {account_status}.{role_status}{mode_status}"
            )
        return (
            f"Your Olid Stores account is {account_status}. Your account role is {account_role}."
            f"{role_status}"
        )

    # Role and account-specific handlers remain fallbacks for non-FAQ intents.
    audience = _chat_audience(request)
    category_question = (
        re.search(r'\bcategor(?:y|ies)\b', text)
        and any(word in text for word in (
            'add', 'create', 'new', 'make', 'manage', 'set up', 'setup',
            'put in', 'put up', 'how do',
        ))
    )
    product_question = (
        re.search(r'\b(products?|items?|catalogue|catalog)\b', text)
        and any(word in text for word in (
            'add', 'create', 'new', 'upload', 'list', 'publish', 'manage',
            'edit', 'put in', 'put up', 'how do', 'my own',
        ))
    )

    if category_question or product_question:
        if audience != 'vendor':
            return (
                "Product and category management is for shop vendors. To start selling, "
                "sign up at /accounts/signup/ and choose \"I want to sell\"; after your "
                "vendor access is set up, you can manage your shop from the Vendor Dashboard. "
                "To shop as a customer, browse /stores/catalog/ and add items to your cart."
            )
        if category_question and not product_question:
            return (
                "To add a category for your shop, open /vendor/categories/ and choose "
                "\"Add category\" (or go directly to /vendor/categories/new/). Save the "
                "category first, then select it when you create or edit a product. These "
                "tools are scoped to your own shop."
            )
        if category_question and product_question:
            return (
                "Start by creating a category at /vendor/categories/new/ if you do not "
                "already have one. Then choose \"Add product\" at /vendor/products/new/, "
                "enter the product details, price and stock, select its category, and save. "
                "Your product list and editing tools are at /vendor/products/; everything "
                "there is scoped to your own shop."
            )
        return (
            "To add a product, open /vendor/products/ and choose \"Add product\" "
            "(or go directly to /vendor/products/new/). Enter the product details, price "
            "and stock, select a category, add its image if available, then save. Create "
            "a category first at /vendor/categories/new/ if you do not have one."
        )

    if audience == 'vendor':
        if any(term in text for term in ('vendor dashboard', 'my shop dashboard', 'manage my shop')):
            return (
                "Your Vendor Dashboard is at /vendor/. From there, use Products to manage "
                "your catalogue, Categories to organise it, Orders to fulfil purchases, "
                "Delivery & pricing to set delivery charges, and Vendor Approval for shop "
                "and payout setup."
            )
        if any(term in text for term in ('customer order', 'orders for my shop', 'shop orders', 'fulfil order', 'fulfill order')):
            return (
                "Open your shop orders at /vendor/orders/. Select an order to review it; "
                "use the available Process, Ship and Deliver actions in sequence as you "
                "fulfil it. Your customer-side purchase history is separate from this vendor inbox."
            )
        if any(term in text for term in ('payout', 'withdraw', 'bank details', 'vendor payment', 'my earnings')):
            return (
                "Manage your payout and bank setup from /vendor/payout/. Your vendor "
                "payment records are at /vendor/payments/, and your balance ledger is at "
                "/vendor/payments/ledger/. Payout availability depends on your shop's approval "
                "and verification status."
            )
        if any(term in text for term in ('delivery price', 'delivery fee', 'delivery settings', 'delivery charge')):
            return (
                "Set your shop's delivery base and prices at /vendor/delivery/. Those "
                "settings apply to your shop; customers see the calculated delivery charge "
                "during checkout."
            )
        if any(term in text for term in ('customer', 'customers', 'find my customers', 'my customers', 'client', 'clients', 'buyer', 'buyers')):
            return (
                "See your customers at /vendor/customers/. You can also view who bought from "
                "you via /vendor/orders/ and your sales analytics at /vendor/analytics/. "
                "Customer contact details are only shown where your shop's privacy settings allow."
            )
        if any(term in text for term in ('logo', 'branding', 'layout', 'font', 'shop styling', 'customise', 'customize', 'appearance')):
            return (
                "Customise your shop's look at /vendor/delivery/ (Shop branding card) or "
                "/vendor/content/. Upload a logo, choose a layout (classic/modern/minimal), "
                "and pick a font family and style for your shop name. The logo appears beside "
                "your shop name on your storefront and dashboard."
            )
        if any(term in text for term in ('approval', 'approve', 'status', 'submitted', 'draft', 'active')):
            return (
                "Check your shop status on /vendor/ (shown as a badge next to your shop name). "
                "If it's draft, complete payout details and submit via /vendor/application/ or "
                "/vendor/payout/. An admin must approve the business before your shop goes active. "
                "Payout verification is handled separately by Paystack."
            )
        if any(term in text for term in ('shop url', 'shop link', 'my shop address', 'store url', 'store link', 'copy link', 'share shop')):
            return (
                "Your shop's public address is /shops/<your-slug>/. Find it on your Vendor "
                "Dashboard and profile page with a Copy button. Share that link so customers "
                "can browse and buy from your shop."
            )
        if any(term in text for term in ('analytics', 'sales', 'revenue', 'stats', 'statistics', 'report')):
            return (
                "View your sales analytics at /vendor/analytics/. Track revenue, orders, "
                "top products and customer trends for your shop."
            )
        if any(term in text for term in ('chat', 'message', 'inbox', 'support chat')):
            return (
                "Manage customer chats from /vendor/chat/. Customers can message you from "
                "your shop page; reply there. The platform bot handles common questions "
                "automatically when you're not online."
            )
        if any(term in text for term in ('feedback', 'review', 'rating')):
            return (
                "See customer feedback and reviews at /vendor/feedback/. Ratings help you "
                "improve your products and service."
            )
        if any(term in text for term in ('lookbook', 'about', 'contact', 'shop details', 'shop info')):
            return (
                "Edit your shop name, tagline, about text and contact details at "
                "/vendor/content/. Your lookbook and about/contact pages are managed there too."
            )

    return None


def _handle_account_query(conv, customer_text, request):
    """Account-specific intent handler. Returns a bot reply string or None.

    Runs BEFORE the generic Tier-1 keyword rules so real, account-scoped data
    wins over scripted answers. Only the logged-in user's own orders/payments
    are ever read; a guest is asked to log in instead of erroring out.
    """
    intent = _classify_account_intent(customer_text)
    try:
        user = getattr(request, 'user', None)
        if not (user and user.is_authenticated):
            if intent is not None:
                return _ACCOUNT_LOGIN_PROMPT
            return _handle_general_query(customer_text, request)
        # Admin/staff get platform-level answers first.
        if (
            _chat_audience(request) == 'admin'
            and (
                getattr(user, 'is_staff', False)
                or getattr(user, 'is_superuser', False)
                or getattr(user, 'role', '') == 'admin'
            )
        ):
            admin_reply = _handle_admin_query(user, customer_text)
            if admin_reply is not None:
                return admin_reply
        if intent is not None:
            return _format_account_answer(user, intent, customer_text)
        # General (no-auth) answers for everyone.
        general_reply = _handle_general_query(customer_text, request)
        if general_reply is not None:
            return general_reply
        return None
    except Exception:
        logger.exception('account_query_failed conv=%s intent=%s', conv.pk, intent)
        return None
    return None


def _try_auto_reply(conv, customer_text, request=None):
    """
    3-tier response system:
      Tier 1 — instant replies (account-specific real data + keyword rule match)
      Tier 2 — AI-powered fallback via Anthropic (grounded, scoped)
      Tier 3 — tell the user their question is in the human support inbox

    Returns the tier that handled the message.
    """
    from core.models import ChatAutoReply
    from core.ai_reply import get_ai_reply
    import re
    from difflib import SequenceMatcher

    vendor_faq_reply = _handle_vendor_faq_query(customer_text, request)
    if vendor_faq_reply is not None:
        _create_gem_reply(conv, request, vendor_faq_reply)
        logger.info('chat_tier=1 vendor_faq conv=%s', conv.pk)
        return 'tier1'

    admin_faq_reply = _handle_admin_faq_query(customer_text, request)
    if admin_faq_reply is not None:
        _create_gem_reply(conv, request, admin_faq_reply)
        logger.info('chat_tier=1 admin_faq conv=%s', conv.pk)
        return 'tier1'

    vendor_reply = _handle_vendor_account_query(customer_text, request)
    if vendor_reply is not None:
        _create_gem_reply(conv, request, vendor_reply)
        logger.info('chat_tier=1 vendor_account conv=%s', conv.pk)
        return 'tier1'

    payout_setup_reply = _handle_vendor_payout_setup_query(customer_text, request)
    if payout_setup_reply is not None:
        _create_gem_reply(conv, request, payout_setup_reply)
        logger.info('chat_tier=1 vendor_payout_boundary conv=%s audience=%s',
                    conv.pk, _chat_audience(request))
        return 'tier1'

    customer_faq_reply = _handle_customer_faq_query(customer_text)
    if customer_faq_reply is not None:
        _create_gem_reply(conv, request, customer_faq_reply)
        logger.info('chat_tier=1 customer_faq conv=%s audience=%s',
                    conv.pk, _chat_audience(request))
        return 'tier1'

    # Role-specific navigation must win over generic customer FAQ keywords.
    role_reply = _handle_role_help_query(customer_text, request)
    if role_reply is not None:
        _create_gem_reply(conv, request, role_reply)
        logger.info('chat_tier=1 role_help conv=%s audience=%s',
                    conv.pk, _chat_audience(request))
        return 'tier1'

    # Tier 1 (a) — account-specific intents with real, user-scoped data
    account_reply = _handle_account_query(conv, customer_text, request)
    if account_reply is not None:
        _create_gem_reply(conv, request, account_reply)
        logger.info('chat_tier=1 account conv=%s intent=%s',
                    conv.pk, _classify_account_intent(customer_text))
        return 'tier1'

    def tokenize(text):
        return re.findall(r'\b[a-z]+\b', text.lower())

    def appears_in_order(phrase_words, message_words):
        position = 0
        for word in phrase_words:
            while position < len(message_words) and message_words[position] != word:
                position += 1
            if position == len(message_words):
                return False
            position += 1
        return True

    def score_keyword(cust_normalized, cust_tokens, kw):
        kw_lower = re.sub(r'\s+', ' ', kw.lower()).strip()
        if not kw_lower:
            return 0

        # Level 1 — exact phrase present in message
        normalized_keyword = re.sub(r'[^a-z0-9]+', ' ', kw_lower).strip()
        if f' {normalized_keyword} ' in f' {cust_normalized} ':
            return len(kw_lower.split()) * 4

        kw_tokens = re.findall(r'\b[a-z]+\b', kw_lower)
        if not kw_tokens:
            return 0

        stop_words = {
            'a', 'an', 'and', 'are', 'as', 'at', 'can', 'do', 'does', 'for',
            'from', 'how', 'i', 'in', 'is', 'it', 'me', 'my', 'of', 'on',
            'or', 'the', 'to', 'what', 'when', 'where', 'which', 'who',
            'will', 'with', 'you', 'your',
        }
        content_tokens = [word for word in kw_tokens if word not in stop_words]
        if not content_tokens:
            content_tokens = kw_tokens

        # Require the meaningful parts of a phrase to match before replying.
        direct_hits = sum(1 for word in content_tokens if word in cust_tokens)
        direct_ratio = direct_hits / len(content_tokens)
        if direct_ratio >= 1.0:
            return len(content_tokens) * 3 if appears_in_order(content_tokens, cust_tokens) else 0
        if len(content_tokens) >= 3 and direct_ratio >= 0.8:
            matched_tokens = [word for word in content_tokens if word in cust_tokens]
            return direct_hits * 2 if appears_in_order(matched_tokens, cust_tokens) else 0

        # Allow a small typo only when most of a specific phrase still matches.
        fuzzy_hits = 0
        fuzzy_positions = []
        for kw_word in content_tokens:
            if len(kw_word) < 4:
                continue
            best_match = max(
                (
                    (SequenceMatcher(None, kw_word, word).ratio(), index)
                    for index, word in enumerate(cust_tokens)
                    if len(word) >= 4 and abs(len(word) - len(kw_word)) <= 2
                ),
                default=(0, -1),
            )
            if best_match[0] >= 0.9:
                fuzzy_hits += 1
                fuzzy_positions.append(best_match[1])
        if (
            fuzzy_hits / len(content_tokens) >= 0.8
            and fuzzy_positions == sorted(fuzzy_positions)
        ):
            return fuzzy_hits * 2

        return 0

    customer_lower = customer_text.lower().strip()
    if not customer_lower:
        return 'tier3'
    customer_normalized = re.sub(r'[^a-z0-9]+', ' ', customer_lower).strip()
    customer_tokens = tokenize(customer_lower)

    _ensure_default_auto_replies()
    audience = _chat_audience(request)
    rules = ChatAutoReply.objects.filter(
        is_active=True,
        audience__in=('all', audience),
    ).order_by('-priority')

    best_rule = None
    best_score = 0.0

    for rule in rules:
        total = sum(
            score_keyword(customer_normalized, customer_tokens, kw)
            for kw in rule.keyword_list()
        )
        weighted = total + rule.priority * 0.01
        if weighted > best_score:
            best_score = weighted
            best_rule = rule

    if best_rule and best_score >= 2.0:
        _create_gem_reply(conv, request, best_rule.response)
        logger.info(
            'chat_tier=1 conv=%s rule="%s" score=%.1f',
            conv.pk, best_rule.question, best_score
        )
        return 'tier1'

    # Tier 2 — AI fallback
    ai_reply, tier, log_info = get_ai_reply(
        conv.pk,
        customer_text,
        store=_chat_store_context(request, conv, _chat_audience(request)),
        audience=_chat_audience(request),
    )
    logger.info(
        'chat_tier=%s conv=%s reason=%s ai_count=%s',
        tier, conv.pk, log_info.get('reason', ''), log_info.get('ai_count', 0)
    )
    if tier == 'tier2' and ai_reply:
        _create_gem_reply(conv, request, ai_reply)
        return 'tier2'

    _create_gem_reply(
        conv,
        request,
        "I couldn't answer that confidently, so I've sent your question to the "
        "Olid Stores support inbox for review. Please keep an eye on this chat "
        "for a response from the team.",
    )

    # Tier 3 — visible human handoff
    return 'tier3'


@require_http_methods(['GET'])
def chat_poll(request, conv_id):
    """Return new messages since `?after=<ISO timestamp>` (customer polling)."""
    conv = _get_conversation(request, conv_id)

    if not conv:
        return JsonResponse({'success': False, 'error': 'Not found.'}, status=404)

    after = request.GET.get('after', '')
    msgs_qs = conv.messages.all()
    if after:
        from django.utils.dateparse import parse_datetime
        dt = parse_datetime(after)
        if dt:
            msgs_qs = msgs_qs.filter(created_at__gt=dt)

    # Mark admin messages as read by the customer
    conv.messages.filter(sender_type='admin', is_read=False).update(is_read=True)

    # Delayed auto-reply: if the vendor is not on their inbox and the last
    # message is from the customer and is older than 5 seconds, let the bot
    # answer (so the customer is not left waiting).
    try:
        last = conv.messages.order_by('-created_at').first()
        if (last and last.sender_type == 'customer'
                and conv.store_id is not None
                and not _vendor_chat_present(conv.store_id)):
            from django.utils import timezone
            from datetime import timedelta
            if (timezone.now() - last.created_at) >= timedelta(seconds=5):
                # Only reply if no admin message has followed.
                admin_after = conv.messages.filter(
                    sender_type='admin', created_at__gt=last.created_at
                ).exists()
                if not admin_after:
                    request.chat_assistant_mode = last.assistant_mode or None
                    _try_auto_reply(conv, last.message, request)
    except Exception:
        pass

    return JsonResponse({
        'success': True,
        'status': conv.status,
        'messages': [
            {
                'id': m.pk,
                'sender_type': m.sender_type,
                'sender_name': m.sender_name,
                'assistant_mode': m.assistant_mode,
                'message': m.message,
                'created_at': m.created_at.isoformat(),
            }
            for m in msgs_qs
        ],
    })


@require_http_methods(['GET'])
def chat_history(request, conv_id):
    """Return the full message history for a conversation (initial load)."""
    conv = _get_conversation(request, conv_id)

    if not conv:
        return JsonResponse({'success': False, 'error': 'Not found.'}, status=404)

    # Mark admin messages as read
    conv.messages.filter(sender_type='admin', is_read=False).update(is_read=True)

    return JsonResponse({
        'success': True,
        'status': conv.status,
        'subject': conv.subject,
        'display_name': conv.display_name,
        'messages': [
            {
                'id': m.pk,
                'sender_type': m.sender_type,
                'sender_name': m.sender_name,
                'assistant_mode': m.assistant_mode,
                'message': m.message,
                'created_at': m.created_at.isoformat(),
            }
            for m in conv.messages.all()
        ],
    })


from django.views.decorators.http import require_http_methods
from django.http import JsonResponse
from django.utils import timezone

@require_http_methods(['POST'])
def newsletter_subscribe(request):
    """Handle newsletter subscription via AJAX."""
    from core.models import Newsletter
    import json
    
    try:
        data = json.loads(request.body)
        email = data.get('email', '').strip().lower()
        
        if not email:
            return JsonResponse({'success': False, 'error': 'Email is required.'}, status=400)
        
        # Validate email format
        from django.core.validators import validate_email
        from django.core.exceptions import ValidationError
        try:
            validate_email(email)
        except ValidationError:
            return JsonResponse({'success': False, 'error': 'Invalid email address.'}, status=400)
        
        # Check if email already exists
        existing = Newsletter.objects.filter(email=email).first()
        if existing:
            if existing.is_active:
                return JsonResponse({'success': False, 'error': 'This email is already subscribed.'}, status=400)
            else:
                # Reactivate subscription
                existing.is_active = True
                existing.unsubscribed_at = None
                existing.save()
                return JsonResponse({'success': True, 'message': 'Welcome back! Your subscription has been reactivated.'})
        
        # Create new subscription
        Newsletter.objects.create(email=email)
        return JsonResponse({'success': True, 'message': 'Thank you for subscribing! You\'ll receive our latest updates.'})
    
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'error': 'Invalid request.'}, status=400)
    except Exception as e:
        return JsonResponse({'success': False, 'error': 'An error occurred. Please try again.'}, status=500)


class ShippingPolicyView(TemplateView):
    template_name = 'shipping_policy.html'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        shipping = _get_sitecontent('shipping')
        context['shipping_title'] = shipping.title if shipping else 'Shipping & Delivery Policy'
        context['shipping_content'] = shipping.content if shipping else ''
        context['shipping_updated'] = shipping.updated_at if shipping else None
        return context


class ReturnsPolicyView(TemplateView):
    template_name = 'returns_policy.html'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        returns = _get_sitecontent('returns')
        context['returns_title'] = returns.title if returns else 'Returns & Refunds Policy'
        context['returns_content'] = returns.content if returns else ''
        context['returns_updated'] = returns.updated_at if returns else None
        return context
