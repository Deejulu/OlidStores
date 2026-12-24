"""
Signup Views - Single-step account creation with auto-generated username.
No email/OTP verification required.
"""
import secrets
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse
from django.shortcuts import render, redirect
from django.contrib.auth import login
from django.contrib import messages
from django.views.decorators.http import require_http_methods
from django.http import JsonResponse, HttpResponse
from django.conf import settings
from django.utils import timezone
from django.contrib.auth.hashers import make_password

from .models import CustomUser, SecurityQuestion, SecurityAnswer, OTPVerification
from .forms import SignupForm, OTPVerifyForm
from .username_utils import generate_unique_username_with_id
from .otp_utils import send_email_otp, send_sms_otp


def _parse_social_links(raw):
    links = {}
    for line in (raw or '').replace('\n', ',').split(','):
        link = line.strip()
        if not link:
            continue
        if not link.startswith(('http://', 'https://')):
            link = 'https://' + link
        try:
            host = urlparse(link).netloc.lower()
        except ValueError:
            continue
        if host.startswith('www.'):
            host = host[4:]
        if host.endswith('.com'):
            host = host[:-4]
        network = host or 'link'
        links[network] = link
    return links


def _create_user_while_hashing_answers(security_answer_inputs, **user_fields):
    with ThreadPoolExecutor(max_workers=min(2, max(1, len(security_answer_inputs)))) as executor:
        answer_hashes = [
            executor.submit(make_password, answer)
            for _, answer in security_answer_inputs
        ]
        user = CustomUser.objects.create_user(**user_fields)
        answer_hashes = [future.result() for future in answer_hashes]
    return user, answer_hashes


def signup(request):
    """
    Single-step signup: collect name, password, and security questions.
    Auto-generate username. No email/OTP required.
    """
    if request.user.is_authenticated:
        return redirect('core:home')
    
    if request.method == 'POST':
        form = SignupForm(request.POST)
        if form.is_valid():
            first_name = form.cleaned_data['first_name']
            last_name = form.cleaned_data['last_name']
            raw_password = form.cleaned_data['password1']
            
            username, account_id = generate_unique_username_with_id(first_name, last_name)
            account_type = form.cleaned_data.get('account_type') or SignupForm.ACCOUNT_CUSTOMER
            security_answer_inputs = [
                (int(question_id), form.cleaned_data[f'security_answer_{i}'].strip().lower())
                for i in range(1, 4)
                if (question_id := form.cleaned_data.get(f'security_question_{i}'))
                and form.cleaned_data.get(f'security_answer_{i}')
            ]

            user, security_answer_hashes = _create_user_while_hashing_answers(
                security_answer_inputs=security_answer_inputs,
                username=username,
                password=raw_password,
                first_name=first_name,
                last_name=last_name,
                email=form.cleaned_data.get('vendor_email') or '',
# phone is UNIQUE, and a UNIQUE column only tolerates repeated
                # NULLs - never a repeated ''. Storing '' for a customer who
                # leaves the field blank made the second such signup die on
                # "UNIQUE constraint failed: users_customuser.phone".
                phone=form.cleaned_data.get('vendor_phone') or None,
                account_id=account_id,
                email_verified=True,
                phone_verified=True,
            )

            # A seller gets a Store in DRAFT with the contact details already on
            # it, so the shop page and the admin's review queue both have
            # something to show. It is NOT active and NOT public: the admin
            # approves it and payout setup activates it. The user's `role` stays
            # 'customer' either way - vendor authority comes from the
            # membership this creates, never from the role field.
            if account_type == SignupForm.ACCOUNT_VENDOR:
                from stores.models import Store, StoreMembership, StoreMembershipRole, StoreStatus

                shop_name = (form.cleaned_data.get('vendor_shop_name') or '').strip()
                social = (form.cleaned_data.get('vendor_social') or '').strip()
                store = Store(
                    name=shop_name or f"{first_name} {last_name}",
                    owner=user,
                    status=StoreStatus.DRAFT,
                    contact_email=form.cleaned_data.get('vendor_email') or '',
                    contact_phone=form.cleaned_data.get('vendor_phone') or '',
                    bank_name=form.cleaned_data['bank_name'].strip(),
                    bank_code=(form.cleaned_data.get('bank_code') or '').strip(),
                    account_number=form.cleaned_data['account_number'].strip(),
                    account_holder_name=form.cleaned_data['account_holder_name'].strip(),
                )
                if social:
                    store.social_links = _parse_social_links(social)
                store.save()

                StoreMembership.objects.create(
                    user=user, store=store, role=StoreMembershipRole.OWNER,
                )

                from delivery.distance import reassign_bands_from_base
                from delivery.models import StoreDeliverySettings

                delivery_settings = StoreDeliverySettings.for_store(store, _skip_recalc=True)
                delivery_settings.base_state = form.cleaned_data['base_state']
                delivery_settings.base_lga = form.cleaned_data['base_lga']
                delivery_settings.base_city = (form.cleaned_data.get('base_city') or '').strip()
                delivery_settings.base_price = form.cleaned_data['base_price']
                delivery_settings.base_price_medium = form.cleaned_data.get('base_price_medium')
                delivery_settings.base_price_large = form.cleaned_data.get('base_price_large')
                delivery_settings.save()
                reassign_bands_from_base(store)
            
            questions = SecurityQuestion.objects.in_bulk({
                question_id for question_id, _ in security_answer_inputs
            })
            SecurityAnswer.objects.bulk_create([
                SecurityAnswer(
                    user=user,
                    question=questions[question_id],
                    answer_hash=answer_hash,
                )
                for (question_id, _), answer_hash in zip(
                    security_answer_inputs, security_answer_hashes
                )
                if question_id in questions
            ])
            
            request.session['credentials_username'] = user.username
            request.session['credentials_account_id'] = user.account_id
            request.session['credentials_password'] = raw_password
            
            login(request, user, backend='django.contrib.auth.backends.ModelBackend')
            # NOTE: do not set the "draft shop" popup here. The credentials page
            # is the immediate next screen and must stay clean; the popup is
            # raised on the vendor dashboard (stores.vendor_views.vendor_home)
            # once the vendor continues, so the two flows never collide.
            return redirect('users:credentials_download')
        else:
            import logging
            logger = logging.getLogger(__name__)
            logger.warning(f"Signup form errors: {form.errors}")
    else:
        form = SignupForm()
    
    security_questions = SecurityQuestion.objects.all()
    from delivery.data_nigeria import NIGERIA_STATES
    import json

    # Bank list for the payout dropdown, so the code is chosen rather than typed.
    from django.core.cache import cache
    banks = cache.get('paystack_banks_nigeria')
    if banks is None:
        banks = []
        try:
            from paystack.client import PaystackClient
            from django.conf import settings
            client = PaystackClient(secret_key=settings.PAYSTACK_SECRET)
            banks = client.list_banks() or []
            cache.set('paystack_banks_nigeria', banks, 86400)
        except Exception:
            banks = []

    response = render(request, 'users/signup.html', {
        'form': form,
        'security_questions': security_questions,
        'delivery_lgas_json': json.dumps({
            state: sorted(lgas) for state, lgas in NIGERIA_STATES.items()
        }),
        'banks': banks,
    })
    # Never let a browser serve a stale signup page (it can otherwise show old
    # field layout / old copy and confuse the new-shop vs existing flow).
    response['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    response['Pragma'] = 'no-cache'
    return response





# ========== Existing User Verification ==========

def verify_existing_user(request):
    """
    Force existing users to verify their email/phone.
    Called when unverified user tries to access protected pages.
    """
    if not request.user.is_authenticated:
        return redirect('users:login')
    
    user = request.user
    
    # Admin users are auto-verified
    if user.role == 'admin':
        user.email_verified = True
        user.phone_verified = True
        user.save()
        return redirect('admin_dashboard:dashboard_home')
    
    # If fully verified, redirect to dashboard
    if user.is_fully_verified:
        return redirect('users:dashboard')
    
    # Only email verification required (phone is optional, no OTP)
    needs_email = not user.email_verified
    
    return render(request, 'users/verify_existing_user.html', {
        'user': user,
        'needs_email': needs_email,
        'needs_phone': False  # Phone OTP disabled - phone is optional field only
    })


def send_existing_user_email_otp(request):
    """Send email OTP for existing user verification."""
    if not request.user.is_authenticated:
        return redirect('users:login')
    
    user = request.user
    
    if user.email_verified:
        messages.info(request, "Your email is already verified.")
        return redirect('users:verify_existing_user')
    
    # Create and send OTP
    otp = OTPVerification.create_otp(
        otp_type='email',
        email=user.email,
        user=user,
        expiry_minutes=settings.OTP_EXPIRY_MINUTES
    )
    
    sent, error_message = send_email_otp(user.email, otp.plaintext_code)
    if sent:
        request.session['existing_email_otp_id'] = otp.id
        messages.success(request, f"Verification code sent to {user.email}")
    else:
        error_text = "Failed to send verification code."
        if error_message and (settings.DEBUG or settings.OTP_DEBUG_MODE):
            error_text += f" ({error_message})"
        messages.error(request, error_text)
    
    return redirect('users:verify_existing_email')


def send_existing_user_phone_otp(request):
    """Send phone OTP for existing user verification."""
    if not request.user.is_authenticated:
        return redirect('users:login')
    
    user = request.user
    
    if user.phone_verified:
        messages.info(request, "Your phone is already verified.")
        return redirect('users:verify_existing_user')
    
    if not user.phone:
        messages.warning(request, "Please update your phone number first.")
        return redirect('users:profile')
    
    # Create and send OTP
    otp = OTPVerification.create_otp(
        otp_type='phone',
        phone=user.phone,
        user=user,
        expiry_minutes=settings.OTP_EXPIRY_MINUTES
    )
    
    if send_sms_otp(user.phone, otp.plaintext_code):
        request.session['existing_phone_otp_id'] = otp.id
        messages.success(request, f"Verification code sent to {user.phone}")
    else:
        messages.error(request, "Failed to send verification code.")
    
    return redirect('users:verify_existing_phone')


def verify_existing_email(request):
    """Verify existing user's email."""
    if not request.user.is_authenticated:
        return redirect('users:login')
    
    user = request.user
    otp_id = request.session.get('existing_email_otp_id')
    
    if user.email_verified:
        return redirect('users:dashboard')
    
    if not otp_id:
        return redirect('users:send_existing_user_email_otp')
    
    if request.method == 'POST':
        form = OTPVerifyForm(request.POST)
        if form.is_valid():
            try:
                otp = OTPVerification.objects.get(id=otp_id)
                success, message = otp.verify(form.cleaned_data['otp_code'])
                
                if success:
                    user.email_verified = True
                    user.phone_verified = True  # Phone always auto-verified (optional field, no OTP required)
                    user.save()
                    request.session.pop('existing_email_otp_id', None)
                    messages.success(request, "Email verified! Your account is now fully verified.")
                    return redirect('users:dashboard')
                else:
                    messages.error(request, message)
            except OTPVerification.DoesNotExist:
                messages.error(request, "Session expired. Please try again.")
                return redirect('users:send_existing_user_email_otp')
    else:
        form = OTPVerifyForm()
    
    return render(request, 'users/verify_otp.html', {
        'form': form,
        'verification_type': 'email',
        'target': user.email,
        'resend_url': 'users:send_existing_user_email_otp',
        'existing_user': True
    })


def verify_existing_phone(request):
    """Verify existing user's phone."""
    if not request.user.is_authenticated:
        return redirect('users:login')
    
    user = request.user
    otp_id = request.session.get('existing_phone_otp_id')
    
    if user.phone_verified:
        return redirect('users:dashboard')
    
    if not user.phone:
        messages.warning(request, "Please add your phone number first.")
        return redirect('users:profile')
    
    if not otp_id:
        return redirect('users:send_existing_user_phone_otp')
    
    if request.method == 'POST':
        form = OTPVerifyForm(request.POST)
        if form.is_valid():
            try:
                otp = OTPVerification.objects.get(id=otp_id)
                success, message = otp.verify(form.cleaned_data['otp_code'])
                
                if success:
                    user.phone_verified = True
                    user.save()
                    request.session.pop('existing_phone_otp_id', None)
                    messages.success(request, "Phone verified! Your account is now fully verified.")
                    return redirect('users:dashboard')
                else:
                    messages.error(request, message)
            except OTPVerification.DoesNotExist:
                messages.error(request, "Session expired. Please try again.")
                return redirect('users:send_existing_user_phone_otp')
    else:
        form = OTPVerifyForm()
    
    return render(request, 'users/verify_otp.html', {
        'form': form,
        'verification_type': 'phone',
        'target': user.phone,
        'resend_url': 'users:send_existing_user_phone_otp',
        'existing_user': True
    })


def credentials_download(request):
    """One-time page showing account credentials after signup."""
    if not request.user.is_authenticated:
        return redirect('users:login')
    
    username = request.session.get('credentials_username')
    account_id = request.session.get('credentials_account_id')
    password = request.session.get('credentials_password')
    
    if not username or not password:
        messages.error(request, "Credentials not available. Please complete signup.")
        return redirect('users:signup')
    
    # Get security questions for this user
    security_answers = SecurityAnswer.objects.filter(user=request.user).select_related('question')
    recovery_questions = [sa.question.question_text for sa in security_answers]
    
    response = render(request, 'users/credentials_download.html', {
        'username': username,
        'account_id': account_id,
        'password': password,
        'recovery_questions': recovery_questions,
    })
    
    # Prevent caching
    response['Cache-Control'] = 'no-store, no-cache, must-revalidate, private'
    response['Pragma'] = 'no-cache'
    response['Expires'] = '0'
    
    return response


def credentials_download_file(request):
    """Generate and download credentials as a text file."""
    if not request.user.is_authenticated:
        return redirect('users:login')
    
    username = request.session.get('credentials_username')
    account_id = request.session.get('credentials_account_id')
    password = request.session.get('credentials_password')
    
    if not username or not password:
        return redirect('users:signup')
    
    security_answers = SecurityAnswer.objects.filter(user=request.user).select_related('question')
    recovery_questions = [sa.question.question_text for sa in security_answers]
    
    content = f"""Olid Stores Account Credentials
============================
Username:      {username}
Account ID:    {account_id}
Password:      {password}

Account Recovery Questions:
"""
    for i, q in enumerate(recovery_questions, 1):
        content += f"{i}. {q}\n"
    
    content += """
============================
IMPORTANT: Keep this file secure and do not share it with anyone.
"""
    
    response = HttpResponse(content, content_type='text/plain')
    response['Content-Disposition'] = f'attachment; filename="credentials-{username}.txt"'
    response['Cache-Control'] = 'no-store, no-cache, must-revalidate, private'
    response['Pragma'] = 'no-cache'
    response['Expires'] = '0'
    
    # Clear credentials from session after download
    for key in ['credentials_username', 'credentials_account_id', 'credentials_password']:
        request.session.pop(key, None)
    
    return response


def account_recovery(request):
    """Recover account using username and security questions (two-step flow)."""
    if request.user.is_authenticated:
        return redirect('users:dashboard')

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        answers = request.POST.getlist('answer', [])

        # Support legacy answer_{id} format if no 'answer' fields were posted
        if not answers:
            answer_keys = [k for k in request.POST if k.startswith('answer_')]
            if answer_keys:
                answers = [request.POST.get(k, '').strip() for k in sorted(answer_keys, key=lambda x: int(x.split('_', 1)[1]))]

        # Step 2: Validate answers if submitted
        if answers and username:
            try:
                user = CustomUser.objects.get(username__iexact=username)
                security_answers = SecurityAnswer.objects.filter(user=user).select_related('question')

                if not security_answers.exists():
                    # No security questions - offer email-based recovery if email exists
                    if user.email:
                        messages.info(request, "This account doesn't have security questions. We'll send a recovery code to your email.")
                        return redirect('users:email_recovery', username=user.username)
                    else:
                        messages.error(request, "Account recovery is not set up for this account. Please contact support.")
                        return redirect('users:account_recovery')

                all_correct = True
                for i, sa in enumerate(security_answers):
                    if i < len(answers):
                        provided = answers[i].strip().lower()
                        from django.contrib.auth.hashers import check_password
                        if not check_password(provided, sa.answer_hash):
                            all_correct = False
                            break
                    else:
                        all_correct = False
                        break

                if all_correct:
                    request.session['recovery_verified'] = True
                    request.session['recovery_username'] = user.username
                    messages.success(request, "Security questions verified! Please set a new password.")
                    return redirect('users:set_new_password')
                else:
                    messages.error(request, "The information provided is incorrect. Please try again.")
                    questions = [
                        {'id': sa.question.id, 'text': sa.question.question_text}
                        for sa in security_answers
                    ]
                    return render(request, 'users/account_recovery.html', {
                        'step': 'questions',
                        'username': username,
                        'questions': questions,
                    })
            except CustomUser.DoesNotExist:
                messages.error(request, "Username not found. Please try again.")

        # If username submitted but no answers yet, show security questions
        if username and not answers:
            try:
                user = CustomUser.objects.get(username__iexact=username)
                security_answers = SecurityAnswer.objects.filter(user=user).select_related('question')

                if not security_answers.exists():
                    # No security questions - offer email-based recovery if email exists
                    if user.email:
                        messages.info(request, "This account doesn't have security questions. We'll send a recovery code to your email.")
                        return redirect('users:email_recovery', username=user.username)
                    else:
                        messages.error(request, "Account recovery is not set up for this account. Please contact support.")
                        return redirect('users:account_recovery')

                questions = [
                    {'id': sa.question.id, 'text': sa.question.question_text}
                    for sa in security_answers
                ]
                return render(request, 'users/account_recovery.html', {
                    'step': 'questions',
                    'username': username,
                    'questions': questions,
                })
            except CustomUser.DoesNotExist:
                messages.error(request, "Username not found. Please try again.")

    # GET request or invalid POST: show username form
    return render(request, 'users/account_recovery.html', {
        'step': 'username',
    })


def set_new_password(request):
    """Allow user to set a new password after successful security question verification."""
    if request.user.is_authenticated:
        return redirect('users:dashboard')
    
    # Verify session has recovery_verified flag
    if not request.session.get('recovery_verified'):
        messages.error(request, "Please complete security question verification first.")
        return redirect('users:account_recovery')
    
    username = request.session.get('recovery_username')
    if not username:
        return redirect('users:account_recovery')
    
    try:
        user = CustomUser.objects.get(username__iexact=username)
    except CustomUser.DoesNotExist:
        messages.error(request, "Account not found.")
        return redirect('users:account_recovery')
    
    if request.method == 'POST':
        new_password = request.POST.get('new_password', '')
        confirm_password = request.POST.get('confirm_password', '')
        
        if not new_password:
            messages.error(request, "Please enter a new password.")
        elif new_password != confirm_password:
            messages.error(request, "Passwords do not match.")
        elif len(new_password) < 8:
            messages.error(request, "Password must be at least 8 characters.")
        else:
            user.set_password(new_password)
            user.save()
            
            # Clear recovery session data
            request.session.pop('recovery_verified', None)
            request.session.pop('recovery_username', None)
            
            messages.success(request, "Password updated successfully! You can now log in with your new password.")
            return redirect('users:login')
    
    return render(request, 'users/set_new_password.html', {
        'username': username,
    })


def recovery_success(request):
    """Show temporary password after successful recovery."""
    temp_password = request.session.pop('recovery_temp_password', None)
    username = request.session.pop('recovery_username', None)
    
    if not temp_password or not username:
        return redirect('users:login')
    
    response = render(request, 'users/recovery_success.html', {
        'username': username,
        'temp_password': temp_password,
    })
    
    response['Cache-Control'] = 'no-store, no-cache, must-revalidate, private'
    response['Pragma'] = 'no-cache'
    response['Expires'] = '0'
    
    return response


def email_recovery(request, username):
    """Send recovery code via email for users without security questions."""
    if request.user.is_authenticated:
        return redirect('users:dashboard')
    
    try:
        user = CustomUser.objects.get(username__iexact=username)
    except CustomUser.DoesNotExist:
        messages.error(request, "Username not found.")
        return redirect('users:account_recovery')
    
    if not user.email:
        messages.error(request, "No email address on this account. Please contact support.")
        return redirect('users:account_recovery')
    
    otp = OTPVerification.create_otp(
        otp_type='email',
        email=user.email,
        user=user,
        expiry_minutes=settings.OTP_EXPIRY_MINUTES
    )
    
    from .otp_utils import send_email_otp
    sent, error_message = send_email_otp(user.email, otp.plaintext_code)
    
    if sent:
        request.session['recovery_email_otp_id'] = otp.id
        request.session['recovery_username'] = user.username
        messages.success(request, f"Recovery code sent to {user.email}")
        return redirect('users:verify_recovery_email')
    else:
        error_text = "Failed to send recovery code."
        if error_message and (settings.DEBUG or settings.OTP_DEBUG_MODE):
            error_text += f" ({error_message})"
        messages.error(request, error_text)
        return redirect('users:account_recovery')


def verify_recovery_email(request):
    """Verify recovery code sent via email and set temporary password."""
    if request.user.is_authenticated:
        return redirect('users:dashboard')
    
    otp_id = request.session.get('recovery_email_otp_id')
    username = request.session.get('recovery_username')
    
    if not otp_id or not username:
        messages.error(request, "Session expired. Please try again.")
        return redirect('users:account_recovery')
    
    try:
        user = CustomUser.objects.get(username__iexact=username)
    except CustomUser.DoesNotExist:
        messages.error(request, "Account not found.")
        return redirect('users:account_recovery')
    
    if request.method == 'POST':
        form = OTPVerifyForm(request.POST)
        if form.is_valid():
            try:
                otp = OTPVerification.objects.get(id=otp_id)
                success, message = otp.verify(form.cleaned_data['otp_code'])
                
                if success:
                    temp_password = secrets.token_urlsafe(12)
                    user.set_password(temp_password)
                    user.save()
                    
                    request.session.pop('recovery_email_otp_id', None)
                    request.session.pop('recovery_username', None)
                    
                    request.session['recovery_temp_password'] = temp_password
                    request.session['recovery_username'] = user.username
                    
                    messages.success(request, "Account recovered successfully! Please log in with your temporary password.")
                    return redirect('users:recovery_success')
                else:
                    messages.error(request, message)
            except OTPVerification.DoesNotExist:
                messages.error(request, "Session expired. Please try again.")
                return redirect('users:email_recovery', username=username)
    else:
        form = OTPVerifyForm()
    
    return render(request, 'users/verify_otp.html', {
        'form': form,
        'verification_type': 'email',
        'target': user.email,
        'resend_url': 'users:resend_recovery_email',
        'resend_kwargs': {'username': username},
        'recovery_mode': True,
    })


def resend_recovery_email(request, username):
    """Resend recovery email."""
    if request.user.is_authenticated:
        return redirect('users:dashboard')
    
    try:
        user = CustomUser.objects.get(username__iexact=username)
    except CustomUser.DoesNotExist:
        messages.error(request, "Username not found.")
        return redirect('users:account_recovery')
    
    if not user.email:
        messages.error(request, "No email address on this account.")
        return redirect('users:account_recovery')
    
    OTPVerification.objects.filter(email=user.email, otp_type='email', is_verified=False).delete()
    
    from django.conf import settings
    otp = OTPVerification.create_otp(
        otp_type='email',
        email=user.email,
        user=user,
        expiry_minutes=settings.OTP_EXPIRY_MINUTES
    )
    
    from .otp_utils import send_email_otp
    sent, error_message = send_email_otp(user.email, otp.plaintext_code)
    
    if sent:
        request.session['recovery_email_otp_id'] = otp.id
        messages.success(request, f"New recovery code sent to {user.email}")
    else:
        error_text = "Failed to send recovery code."
        if error_message and (settings.DEBUG or settings.OTP_DEBUG_MODE):
            error_text += f" ({error_message})"
        messages.error(request, error_text)
    
    return redirect('users:verify_recovery_email')
