from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Max, Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import urlencode
from django.views.decorators.http import require_http_methods, require_POST

from orders.models import Order

from .admin_views import superuser_required
from .ledger import ledger_for
from .models import (
	Store,
	StoreAdjustment,
	StoreStatus,
	StoreStatusEvent,
	VendorConversation,
	VendorMessage,
)
from .scopes import vendor_scope


class AdjustmentForm(forms.Form):
	order = forms.ModelChoiceField(queryset=Order.objects.none())
	amount = forms.DecimalField(
		min_value=0.01,
		max_digits=10,
		decimal_places=2,
		help_text='Positive amount deducted from the vendor entitlement.',
	)
	reason = forms.CharField(
		widget=forms.Textarea(attrs={'rows': 3}),
		max_length=5000,
	)
	external_reference = forms.CharField(
		required=False,
		max_length=120,
		help_text='Optional reference for the separately processed refund or chargeback.',
	)

	def __init__(self, *args, store=None, **kwargs):
		super().__init__(*args, **kwargs)
		for field in self.fields.values():
			field.widget.attrs.setdefault(
				'class',
				'form-select' if isinstance(field, forms.ModelChoiceField) else 'form-control',
			)
		if store is not None:
			self.fields['order'].queryset = (
				Order.objects.filter(store=store).order_by('-created_at')
			)

	def clean_reason(self):
		reason = self.cleaned_data['reason'].strip()
		if not reason:
			raise forms.ValidationError('A reason is required.')
		return reason


class NewConversationForm(forms.Form):
	subject = forms.CharField(max_length=200)
	message = forms.CharField(
		max_length=5000,
		widget=forms.Textarea(attrs={'rows': 4}),
	)

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		self.fields['subject'].widget.attrs['class'] = 'form-control'
		self.fields['message'].widget.attrs['class'] = 'form-control'


class MessageForm(forms.Form):
	message = forms.CharField(
		max_length=5000,
		widget=forms.Textarea(attrs={'rows': 4}),
	)

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		self.fields['message'].widget.attrs['class'] = 'form-control'


def _user_display_name(user):
	return user.get_full_name().strip() or user.get_username()


def _append_message(conversation, user, sender_type, text):
	message = VendorMessage(
		conversation=conversation,
		sender_type=sender_type,
		sender=user,
		sender_name=_user_display_name(user),
		message=text.strip(),
	)
	message.save()
	conversation.save(update_fields=['updated_at'])
	return message


def _record_admin_store_access(request, store, action):
	StoreStatusEvent.objects.create(
		store=store,
		from_status=store.status,
		to_status=store.status,
		actor=request.user,
		note=action,
	)


@superuser_required
@require_http_methods(['GET', 'POST'])
def admin_adjustments(request):
	store_slug = request.GET.get('store', '').strip()
	stores = Store.objects.order_by('name')
	store = None
	if store_slug:
		store = get_object_or_404(Store, slug=store_slug)
		_record_admin_store_access(request, store, 'admin_viewed_ledger_adjustments')

	form_data = request.POST if request.method == 'POST' else None
	form = AdjustmentForm(form_data, store=store)
	if request.method == 'POST':
		if store is None:
			raise Http404('Choose a shop before recording an adjustment.')
		if form.is_valid():
			order = form.cleaned_data['order']
			adjustment = StoreAdjustment(
				store=store,
				order=order,
				amount=form.cleaned_data['amount'],
				reason=form.cleaned_data['reason'],
				external_reference=form.cleaned_data['external_reference'].strip(),
				actor=request.user,
			)
			with transaction.atomic():
				adjustment.save()
				_record_admin_store_access(
					request, store, f'admin_recorded_ledger_adjustment:{adjustment.pk}',
				)
			messages.success(
				request,
				f'Adjustment of {adjustment.amount} recorded for order {order.number}. '
				'This records the ledger effect; it does not issue a customer refund.',
			)
			url = reverse('stores_admin:admin_adjustments')
			return redirect(f'{url}?{urlencode({"store": store.slug})}')

	adjustments = (
		StoreAdjustment.objects
		.filter(store=store)
		.select_related('order', 'actor')
		if store else StoreAdjustment.objects.none()
	)
	summary = ledger_for(store).as_dict() if store else None
	return render(request, 'stores/admin/adjustments.html', {
		'stores': stores,
		'store': store,
		'form': form,
		'adjustments': adjustments,
		'entitlement': summary,
	})


@vendor_scope()
def vendor_adjustments(request):
	store = request.store
	commission = 0 if request.user.is_superuser else None
	entitlement = ledger_for(store, commission_rate=commission).as_dict()
	return render(request, 'stores/vendor/adjustments.html', {
		'store': store,
		'entitlement': entitlement,
		'net_share_percent': 100 - entitlement['commission_rate'],
		'adjustments': (
			StoreAdjustment.objects.filter(store=store)
			.select_related('order')
			.order_by('-created_at', '-pk')
		),
	})


@vendor_scope()
@require_POST
def vendor_chat_heartbeat(request):
	"""Record that this vendor is currently viewing their chat inbox."""
	from django.core.cache import cache
	store = request.store
	cache.set(f'vendor_chat_present_{store.pk}', True, timeout=15)
	return JsonResponse({'ok': True})


@vendor_scope()
def vendor_conversations(request):
	"""The vendor's messages: platform support first, customer chats below.
	interchangeable. A support thread is between this shop and the platform
	admin; a customer chat is between this shop's buyer and whoever answered it,
	from the same store-scoped thread the customer's header chat widget writes
	to. The admin thread is pinned above the customer list rather than sorted
	among them, because "the platform replied to me" is the one row on this page
	that is about the shop rather than about a sale, and a thread list ordered by
	recency buries it the moment a customer writes.
	"""
	from core.models import ChatConversation

	store = request.store

	support_threads = (
		VendorConversation.objects
		.filter(store=store)
		.annotate(
			message_count=Count('messages'),
			last_message_at=Max('messages__created_at'),
		)
		.order_by('-updated_at', '-pk')
	)

	customer_threads = (
		ChatConversation.objects
		.filter(store=store)
		.annotate(
			message_count=Count('messages'),
			last_message_at=Max('messages__created_at'),
		)
		.order_by('-updated_at', '-pk')
	)

	# "The admin has an open thread with me" is the badge worth showing, so it
	# is counted here rather than left for the template to work out.
	open_support = support_threads.filter(
		status=VendorConversation.STATUS_OPEN,
	).count()
	last_admin_message_at = (
		VendorMessage.objects
		.filter(
			conversation__store=store,
			sender_type=VendorMessage.SENDER_ADMIN,
		)
		.order_by('-created_at')
		.values_list('created_at', flat=True)
		.first()
	)

	# The admin's own chat inbox template, with this shop's threads. The platform
	# conversation is pinned above the customer list by the template, because
	# that is the thread a vendor has to answer - see the docstring above.
	#
	# Customer threads stay a read-only list, as they were on this vendor's own
	# page: they are the customer's conversations, and the reply channel for a
	# sale is the order. Only the platform thread is a link.
	open_count = customer_threads.filter(status=ChatConversation.OPEN).count() \
		if hasattr(ChatConversation, 'OPEN') else \
		customer_threads.filter(status='open').count()
	closed_count = customer_threads.filter(status='closed').count()
	total_unread = sum(c.unread_admin_count for c in customer_threads)

	status_filter = (request.GET.get('status') or '').strip()
	if status_filter in ('open', 'closed'):
		customer_threads = customer_threads.filter(status=status_filter)

	search_query = (request.GET.get('q') or '').strip()
	if search_query:
		from django.db.models import Q

		customer_threads = customer_threads.filter(
			Q(guest_name__icontains=search_query)
			| Q(guest_email__icontains=search_query)
			| Q(subject__icontains=search_query)
			| Q(user__username__icontains=search_query)
			| Q(user__first_name__icontains=search_query)
		)

	return render(request, 'admin_dashboard/chat_list.html', {
		'store': store,
		'vendor_mode': True,
		'conversations': customer_threads,
		# Pinned above the customer list by the template.
		'support_threads': support_threads,
		'open_support': open_support,
		'last_admin_message_at': last_admin_message_at,
		# Header counts and filters, same keys the admin's view uses.
		'open_count': open_count,
		'closed_count': closed_count,
		'total_unread': total_unread,
		'status_filter': status_filter,
		'search_query': search_query,
		'chat_list_url': reverse('stores_vendor:messages'),
	})


@vendor_scope()
@require_http_methods(['GET', 'POST'])
def vendor_new_conversation(request):
	store = request.store
	form_data = request.POST if request.method == 'POST' else None
	form = NewConversationForm(form_data)
	if request.method == 'POST' and form.is_valid():
		with transaction.atomic():
			conversation = VendorConversation.objects.create(
				store=store,
				subject=form.cleaned_data['subject'].strip(),
			)
			_append_message(
				conversation,
				request.user,
				VendorMessage.SENDER_VENDOR,
				form.cleaned_data['message'],
			)
		messages.success(request, 'Your message has been sent to platform support.')
		return redirect('stores_vendor:message', conversation_id=conversation.pk)
	return render(request, 'stores/vendor/message_form.html', {
		'store': store,
		'form': form,
		'page_title': 'New support message',
	})


@vendor_scope()
@require_http_methods(['GET', 'POST'])
def vendor_conversation(request, conversation_id):
	store = request.store
	conversation = get_object_or_404(
		VendorConversation.objects.prefetch_related('messages'),
		pk=conversation_id,
		store=store,
	)
	form_data = request.POST if request.method == 'POST' else None
	form = MessageForm(form_data)
	if request.method == 'POST':
		if conversation.status != VendorConversation.STATUS_OPEN:
			messages.error(request, 'This conversation is closed.')
			return redirect('stores_vendor:message', conversation_id=conversation.pk)
		if form.is_valid():
			_append_message(
				conversation,
				request.user,
				VendorMessage.SENDER_VENDOR,
				form.cleaned_data['message'],
			)
			return redirect('stores_vendor:message', conversation_id=conversation.pk)
	return render(request, 'stores/vendor/message_detail.html', {
        'store': store,
        'conversation': conversation,
        'form': form,
        'can_reply': conversation.status == VendorConversation.STATUS_OPEN,
    })


@vendor_scope()
@require_http_methods(['GET', 'POST'])
def vendor_customer_conversation(request, conversation_id):
    """Vendor replies to a customer chat (core ChatConversation)."""
    from core.models import ChatConversation, ChatMessage

    store = request.store
    conversation = get_object_or_404(
        ChatConversation.objects.prefetch_related('messages'),
        pk=conversation_id,
        store=store,
    )
    form_data = request.POST if request.method == 'POST' else None
    form = MessageForm(form_data)
    if request.method == 'POST':
        if conversation.status != ChatConversation.STATUS_OPEN:
            messages.error(request, 'This conversation is closed.')
            return redirect('stores_vendor:customer_message', conversation_id=conversation.pk)
        if form.is_valid():
            ChatMessage.objects.create(
                conversation=conversation,
                sender_type='admin',
                sender_name=request.user.get_full_name() or request.user.username,
                message=form.cleaned_data['message'],
            )
            conversation.save(update_fields=['updated_at'])
            messages.success(request, 'Reply sent to customer.')
            return redirect('stores_vendor:customer_message', conversation_id=conversation.pk)
    return render(request, 'stores/vendor/customer_message_detail.html', {
        'store': store,
        'conversation': conversation,
        'form': form,
        'can_reply': conversation.status == ChatConversation.STATUS_OPEN,
    })


@superuser_required
def admin_vendor_conversations(request):
	"""The admin's vendor inbox, laid out like a messaging app.

	Left pane: every vendor, searchable, active ones first. Right pane: the thread
	with whichever vendor is selected.

	One row per shop rather than one per thread. A thread list can only show
	shops that have already written in, which makes the shops that need chasing
	the invisible ones - the whole point of an inbox is reaching the person who
	has not spoken yet. Selecting a shop opens its thread with the admin, and
	opens one if that shop has never written in, because the admin is allowed to
	start the conversation.

	``?q=`` searches name, slug and owner, because an operator looking for a shop
	knows one of those and not the thread subject. Counts and last-activity times
	are annotated onto the shop rows rather than computed per row in the
	template, so a long list stays a handful of queries.
	"""
	from django.db.models import Q

	stores = (
		Store.objects
		.annotate(
			thread_count=Count('vendor_conversations', distinct=True),
			open_threads=Count(
				'vendor_conversations', distinct=True,
				filter=Q(vendor_conversations__status=VendorConversation.STATUS_OPEN),
			),
			last_message_at=Max('vendor_conversations__updated_at'),
			customer_threads=Count('chat_conversations', distinct=True),
		)
		.order_by(
			# Shops with something to answer float up; the rest keep a stable,
			# alphabetical order below them rather than disappearing.
			'-open_threads',
			'-last_message_at',
			'name',
		)
	)

	search = (request.GET.get('q') or '').strip()
	if search:
		stores = stores.filter(
			Q(name__icontains=search)
			| Q(slug__icontains=search)
			| Q(owner__username__icontains=search)
		)

	# The selected thread. ?shop= opens (or creates) that vendor's thread, which
	# is what makes the left pane a set of links rather than a dead end.
	selected_slug = (request.GET.get('shop') or '').strip()
	conversation = None
	if selected_slug:
		selected_store = get_object_or_404(Store, slug=selected_slug)
		conversation = (
			VendorConversation.objects
			.filter(store=selected_store, status=VendorConversation.STATUS_OPEN)
			.order_by('-updated_at', '-pk')
			.first()
		)
		if conversation is None:
			conversation = VendorConversation.objects.create(
				store=selected_store,
				subject=f'Platform support: {selected_store.name}',
			)
		_record_admin_store_access(request, selected_store, 'admin_opened_vendor_message')
		conversation = (
			VendorConversation.objects
			.select_related('store')
			.prefetch_related('messages')
			.get(pk=conversation.pk)
		)

	# Active vendors first, because that is who the operator is working with.
	# The rest stay reachable underneath rather than being hidden: a suspended
	# shop is often the one that needs a message.
	active = [store for store in stores if store.status == StoreStatus.ACTIVE]
	others = [store for store in stores if store.status != StoreStatus.ACTIVE]

	return render(request, 'stores/admin/vendor_messages.html', {
		'stores': active,
		'other_stores': others,
		'conversation': conversation,
		'selected_slug': selected_slug,
		'search': search,
		'form': MessageForm(),
		# The composer inside this page posts at the conversation's own endpoint,
		# then comes back here, so sending does not throw you out of the inbox.
		'reply_action': (
			reverse('stores_admin:admin_vendor_message', args=[conversation.pk])
			if conversation else ''
		),
		'reply_next': request.get_full_path(),
	})


@superuser_required
def admin_vendor_conversation_for_store(request, store_slug):
	"""Open the admin's thread with one shop, creating it if there is none.

	An admin messaging a vendor who has never contacted support is the whole
	reason this page lists shops. The thread is created empty and marked open, so
	the vendor sees it pinned at the top of their inbox with the admin's first
	message in it, exactly as if they had started it.
	"""
	store = get_object_or_404(Store, slug=store_slug)

	conversation = (
		VendorConversation.objects
		.filter(store=store, status=VendorConversation.STATUS_OPEN)
		.order_by('-updated_at', '-pk')
		.first()
	)
	if conversation is None:
		conversation = VendorConversation.objects.create(
			store=store,
			subject=f'Platform support: {store.name}',
		)

	_record_admin_store_access(request, store, 'admin_opened_vendor_message')
	return redirect(
		'stores_admin:admin_vendor_message',
		conversation_id=conversation.pk,
	)


@superuser_required
@require_http_methods(['GET', 'POST'])
def admin_vendor_conversation(request, conversation_id):
	conversation = get_object_or_404(
		VendorConversation.objects.select_related('store').prefetch_related('messages'),
		pk=conversation_id,
	)
	_record_admin_store_access(request, conversation.store, 'admin_viewed_vendor_message')
	form_data = request.POST if request.method == 'POST' else None
	form = MessageForm(form_data)
	if request.method == 'POST':
		action = request.POST.get('action')
		if action in ('close', 'reopen'):
			conversation.status = (
				VendorConversation.STATUS_CLOSED
				if action == 'close'
				else VendorConversation.STATUS_OPEN
			)
			conversation.save(update_fields=['status', 'updated_at'])
			_record_admin_store_access(
				request, conversation.store, f'admin_{action}_vendor_conversation',
			)
			verb = 'reopened' if action == 'reopen' else 'closed'
			messages.success(request, f'Conversation {verb}.')
			return redirect(
				'stores_admin:admin_vendor_message',
				conversation_id=conversation.pk,
			)
		if conversation.status != VendorConversation.STATUS_OPEN:
			messages.error(request, 'This conversation is closed.')
		elif form.is_valid():
			_append_message(
				conversation,
				request.user,
				VendorMessage.SENDER_ADMIN,
				form.cleaned_data['message'],
			)
			_record_admin_store_access(
				request, conversation.store, 'admin_replied_to_vendor_message',
			)
			messages.success(request, 'Your reply has been sent.')
			# "next" is how the composer inside the two-pane inbox returns to the
			# inbox after sending. Accepted only when it is a path on this site, so
			# it cannot be used to bounce the admin off to another host.
			destination = request.POST.get('next', '')
			if destination.startswith('/platform/admin/messages'):
				return redirect(destination)
			return redirect(
				'stores_admin:admin_vendor_message',
				conversation_id=conversation.pk,
			)
	return render(request, 'stores/admin/vendor_message_detail.html', {
		'conversation': conversation,
		'form': form,
		'can_reply': conversation.status == VendorConversation.STATUS_OPEN,
		'back_url': request.META.get('HTTP_REFERER')
		if request.META.get('HTTP_REFERER', '').startswith('/') or '://' in request.META.get('HTTP_REFERER', '')
		else reverse('stores_admin:admin_vendor_messages'),
	})
