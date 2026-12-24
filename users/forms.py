from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from .models import Feedback

class FeedbackForm(forms.ModelForm):
    class Meta:
        model = Feedback
        fields = ['message']
        widgets = {
            'message': forms.Textarea(attrs={'class': 'form-control', 'rows': 4, 'placeholder': 'Your feedback...'}),
        }

from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth import get_user_model

# Allow login with email or username
class EmailOrUsernameAuthenticationForm(AuthenticationForm):
    username = forms.CharField(label="Username or Email")

    def clean(self):
        username = self.cleaned_data.get('username')
        password = self.cleaned_data.get('password')
        UserModel = get_user_model()
        if username and password:
            try:
                user = UserModel.objects.get(email__iexact=username)
                username = user.username
            except UserModel.DoesNotExist:
                pass
            self.cleaned_data['username'] = username
        return super().clean()
from django import forms
from django.contrib.auth.forms import UserCreationForm
from .models import CustomUser

class CustomUserCreationForm(UserCreationForm):
    email = forms.EmailField(required=True)

    class Meta:
        model = CustomUser
        fields = ("username", "email", "password1", "password2")

    def clean_email(self):
        email = self.cleaned_data.get("email")
        if CustomUser.objects.filter(email=email).exists():
            raise forms.ValidationError("A user with that email already exists.")
        return email


class ProfileEditForm(forms.Form):
    first_name = forms.CharField(
        max_length=150, required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'First name'})
    )
    last_name = forms.CharField(
        max_length=150, required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Last name'})
    )
    email = forms.EmailField(
        required=True,
        widget=forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'Email address'})
    )
    phone = forms.CharField(
        max_length=20, required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. +2348012345678'})
    )
    address = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Delivery address'})
    )
    avatar = forms.ImageField(
        required=False,
        widget=forms.FileInput(attrs={'class': 'd-none', 'accept': 'image/*', 'id': 'avatar-upload-input'})
    )

    def clean_email(self):
        email = self.cleaned_data.get('email')
        from django.contrib.auth import get_user_model
        User = get_user_model()
        # Will validate uniqueness in the view (need to exclude current user)
        return email


class AddressForm(forms.ModelForm):
    class Meta:
        from .models import Address
        model = Address
        fields = ['full_name', 'phone', 'address_line', 'is_default']
        widgets = {
            'full_name': forms.TextInput(attrs={
                'class': 'form-control', 'placeholder': 'Full name for delivery'
            }),
            'phone': forms.TextInput(attrs={
                'class': 'form-control', 'placeholder': 'e.g. +2348012345678'
            }),
            'address_line': forms.Textarea(attrs={
                'class': 'form-control', 'rows': 3,
                'placeholder': 'Street address, city, state'
            }),
            'is_default': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


# ============ OTP Verification Forms ============

import re

class SignupForm(forms.Form):
    """Single-step signup: name, password, and security questions. No email/OTP.

    A person chooses whether they are here to BUY or to SELL. That choice does
    NOT set the user's `role` - vendor authorisation comes from StoreMembership
    only, so someone can sell on one shop and buy from another. What the choice
    does is collect the extra contact details a shop needs, and mark the
    application for review.
    """

    ACCOUNT_CUSTOMER = 'customer'
    ACCOUNT_VENDOR = 'vendor'
    ACCOUNT_TYPE_CHOICES = [
        (ACCOUNT_CUSTOMER, 'I only want to shop'),
        (ACCOUNT_VENDOR, 'I want to shop and sell'),
    ]

    account_type = forms.ChoiceField(
        choices=ACCOUNT_TYPE_CHOICES,
        # Not required, and absent means customer. A newly added field must not
        # lock out anyone posting the older payload - including cached pages and
        # any integration that signs users up directly.
        required=False,
        initial=ACCOUNT_CUSTOMER,
        label='What brings you here?',
        widget=forms.RadioSelect(attrs={'class': 'form-check-input'}),
    )
    # Shop contact details. Only required when the person chose to sell; the
    # hidden/shown behaviour in the template follows account_type.
    vendor_email = forms.EmailField(
        required=False,
        label='Business email',
        widget=forms.EmailInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': ' ',
        }),
    )
    vendor_phone = forms.CharField(
        max_length=20,
        required=False,
        label='Phone number',
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': ' ',
        }),
    )
    vendor_social = forms.CharField(
        required=False,
        label='Social or website links',
        widget=forms.Textarea(attrs={
            'class': 'form-control form-control-lg',
            'rows': 3,
            'placeholder': 'https://instagram.com/your_shop, https://facebook.com/your_shop',
        }),
    )

    def clean_vendor_social(self):
        # The template renders visible per-row inputs named ``social_link_input``
        # and mirrors them into a hidden ``vendor_social`` field with JavaScript.
        # Fall back to the raw inputs so the form still validates when JS is
        # unavailable, the mirror did not run, or a stale page is submitted.
        raw = (self.cleaned_data.get('vendor_social') or '').strip()
        if not raw:
            raw_inputs = self.data.get('social_link_input')
            if isinstance(raw_inputs, str):
                raw = raw_inputs.strip()
            elif isinstance(raw_inputs, (list, tuple)):
                raw = '\n'.join(str(v).strip() for v in raw_inputs if str(v).strip())
        if not raw:
            return ''
        # Tolerate values that arrive HTML-escaped (e.g. "&amp;" instead of "&")
        # or padded with whitespace, which can happen when a form is re-rendered
        # or submitted from a cached page.
        raw = raw.replace('&amp;', '&').replace('&#038;', '&').replace('&#38;', '&')
        links = []
        for part in raw.replace('\n', ',').split(','):
            link = part.strip()
            if not link:
                continue
            if ' ' in link:
                link = link.replace(' ', '')
            if not link.startswith(('http://', 'https://')):
                link = 'https://' + link
            try:
                URLValidator()(link)
            except ValidationError:
                raise ValidationError(f"Enter a valid link: {link}")
            links.append(link)
        return '\n'.join(links)
    vendor_shop_name = forms.CharField(
        max_length=120,
        required=False,
        label='Shop name',
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': ' ',
        }),
    )
    first_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': ' ',
            'autofocus': True
        })
    )
    last_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': ' '
        })
    )
    password1 = forms.CharField(
        widget=forms.PasswordInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': ' '
        })
    )
    password2 = forms.CharField(
        widget=forms.PasswordInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': ' '
        })
    )
    # Vendor-only fields
    base_state = forms.ChoiceField(
        choices=[('', 'Select state')],
        required=False,
        label='Base state',
        widget=forms.Select(attrs={'class': 'form-control form-control-lg'}),
    )
    base_lga = forms.ChoiceField(
        choices=[('', 'Select L.G.A.')],
        required=False,
        label='Base L.G.A.',
        widget=forms.Select(attrs={'class': 'form-control form-control-lg'}),
    )
    base_price = forms.DecimalField(
        max_digits=10, decimal_places=2, min_value=0, required=False,
        label='Base delivery price',
        widget=forms.NumberInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': ' ',
            'step': '1',
            'min': '0',
        }),
    )
    base_price_medium = forms.DecimalField(
        max_digits=10, decimal_places=2, min_value=0, required=False,
        label='Base delivery price (Medium)',
        widget=forms.NumberInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': ' ',
            'step': '1',
            'min': '0',
        }),
    )
    base_price_large = forms.DecimalField(
        max_digits=10, decimal_places=2, min_value=0, required=False,
        label='Base delivery price (Large)',
        widget=forms.NumberInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': ' ',
            'step': '1',
            'min': '0',
        }),
    )
    # Town / area within the base LGA — collected at signup so the shop
    # page and the admin's review queue both have it ready.
    base_city = forms.ChoiceField(
        choices=[('', 'Select town (optional)')],
        required=False,
        label='Base town / area',
        widget=forms.Select(attrs={'class': 'form-control form-control-lg'}),
    )
    # Payout details, collected at signup so the admin has the complete
    # picture when reviewing the application.
    bank_name = forms.CharField(
        required=False,
        label='Bank name',
        max_length=100,
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': ' ',
        }),
    )
    bank_code = forms.CharField(
        required=False,
        label='Bank code',
        max_length=10,
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': ' ',
        }),
    )
    account_number = forms.CharField(
        max_length=20,
        required=False,
        label='Account number',
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': ' ',
        }),
    )
    account_holder_name = forms.CharField(
        max_length=120,
        required=False,
        label='Account holder name',
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': ' ',
        }),
    )
    security_question_1 = forms.ChoiceField(
        choices=[],
        required=True,
        label='Security Question 1',
        widget=forms.Select(attrs={'class': 'form-control form-control-lg'})
    )
    security_answer_1 = forms.CharField(
        max_length=255,
        required=True,
        label='Answer',
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': ' '
        })
    )
    security_question_2 = forms.ChoiceField(
        choices=[],
        required=True,
        label='Security Question 2',
        widget=forms.Select(attrs={'class': 'form-control form-control-lg'})
    )
    security_answer_2 = forms.CharField(
        max_length=255,
        required=True,
        label='Answer',
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': ' '
        })
    )
    security_question_3 = forms.ChoiceField(
        choices=[],
        required=True,
        label='Security Question 3',
        widget=forms.Select(attrs={'class': 'form-control form-control-lg'})
    )
    security_answer_3 = forms.CharField(
        max_length=255,
        required=True,
        label='Answer',
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': ' '
        })
    )
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .models import SecurityQuestion
        from delivery.data_nigeria import NIGERIA_STATES

        states = sorted(NIGERIA_STATES)
        self.fields['base_state'].choices = [('', 'Select state')] + [
            (state, state) for state in states
        ]
        selected_state = self.data.get(self.add_prefix('base_state'), '')
        lgas = NIGERIA_STATES.get(selected_state, {})
        self.fields['base_lga'].choices = [('', 'Select L.G.A.')] + [
            (lga, lga) for lga in sorted(lgas)
        ]
        # Base town choices are populated by JS from /delivery/towns/by-lga/
        # when the vendor selects a state / L.G.A. On POST the same reviewed
        # towns for the submitted state/LGA must be valid choices, otherwise
        # every vendor who picks a town is refused at signup.
        selected_lga = self.data.get(self.add_prefix('base_lga'), '')
        town_choices = [('', 'Select town (optional)')]
        if selected_state and selected_lga:
            from delivery.models import Town
            town_choices += [
                (name, name) for name in Town.objects.filter(
                    city__state__iexact=selected_state,
                    lga__lga__iexact=selected_lga,
                    is_active=True,
                    is_reviewed=True,
                    needs_decision=False,
                ).order_by('sort_order', 'name').values_list('name', flat=True)
            ]
        self.fields['base_city'].choices = town_choices

        questions = SecurityQuestion.objects.all().order_by('question_key')
        choices = [('', '--- Select a question ---')] + [(q.id, q.question_text) for q in questions]
        self.fields['security_question_1'].choices = choices
        self.fields['security_question_2'].choices = choices
        self.fields['security_question_3'].choices = choices
    
    def clean_first_name(self):
        first_name = self.cleaned_data.get('first_name')
        if not first_name or len(first_name.strip()) < 2:
            raise forms.ValidationError("Please enter your first name (at least 2 characters).")
        if not first_name.replace(' ', '').replace('-', '').isalpha():
            raise forms.ValidationError("First name should only contain letters.")
        return first_name.strip().title()
    
    def clean_vendor_phone(self):
        # CustomUser.phone is unique, so a number already on an account has to
        # be reported here. Left to the database it surfaces as a 500 at signup.
        phone = (self.cleaned_data.get('vendor_phone') or '').strip()
        if not phone:
            return phone
        from .models import CustomUser
        if CustomUser.objects.filter(phone=phone).exists():
            raise forms.ValidationError("An account already exists with this phone number. Log in to that account, then use Add another shop to create a second shop under it.")
        return phone

    def clean_vendor_email(self):
        email = (self.cleaned_data.get('vendor_email') or '').strip()
        if not email:
            return email
        # Only treat as a duplicate when someone is actually opening a shop.
        if (self.data.get('account_type') or self.ACCOUNT_CUSTOMER) != self.ACCOUNT_VENDOR:
            return email
        from stores.models import Store
        if Store.objects.filter(contact_email__iexact=email).exists():
            raise forms.ValidationError("An account/shop already uses this email. Log in to that account, then use Add another shop to create a second shop under it.")
        return email

    def clean_account_number(self):
        number = (self.cleaned_data.get('account_number') or '').strip()
        if not number:
            return number
        if (self.data.get('account_type') or self.ACCOUNT_CUSTOMER) != self.ACCOUNT_VENDOR:
            return number
        from stores.models import Store
        if Store.objects.filter(account_number=number).exists():
            raise forms.ValidationError("This bank account is already linked to another shop.")
        return number

    def clean_last_name(self):
        last_name = self.cleaned_data.get('last_name')
        if not last_name or len(last_name.strip()) < 2:
            raise forms.ValidationError("Please enter your last name / surname (at least 2 characters).")
        if not last_name.replace(' ', '').replace('-', '').isalpha():
            raise forms.ValidationError("Last name should only contain letters.")
        return last_name.strip().title()
    
    def clean(self):
        cleaned_data = super().clean()
        password1 = cleaned_data.get('password1')
        password2 = cleaned_data.get('password2')

        # A seller must give the details a shop needs to be contactable. These
        # are collected here rather than at approval time so a vendor who is
        # approved has them ready.
        if (cleaned_data.get('account_type') or self.ACCOUNT_CUSTOMER) == self.ACCOUNT_VENDOR:
            missing = []
            for field, label in (
                ('vendor_email', 'business email'),
                ('vendor_phone', 'phone number'),
                ('vendor_shop_name', 'shop name'),
                ('base_state', 'base state'),
                ('base_lga', 'base L.G.A.'),
                ('base_price', 'base delivery price'),
                ('bank_name', 'bank name'),
                ('account_number', 'account number'),
                ('account_holder_name', 'account holder name'),
            ):
                value = cleaned_data.get(field)
                if value is None or (isinstance(value, str) and not value.strip()):
                    # Don't pile a "required" message on top of a more specific
                    # one already raised by the field's own clean_* method.
                    if self.errors.get(field):
                        continue
                    article = 'An' if label[:1].lower() in 'aeiou' else 'A'
                    self.add_error(field, f'{article} {label} is required to open a shop.')
                    missing.append(label)
            if missing:
                raise forms.ValidationError(
                    'To open a shop we need: ' + ', '.join(missing) + '.'
                )

        if password1 and password2:
            if password1 != password2:
                raise forms.ValidationError("Passwords don't match.")
            if len(password1) < 8:
                raise forms.ValidationError("Password must be at least 8 characters.")
        
        # Ensure security questions are unique
        q1 = cleaned_data.get('security_question_1')
        q2 = cleaned_data.get('security_question_2')
        q3 = cleaned_data.get('security_question_3')
        if q1 and q2 and q3:
            if len({q1, q2, q3}) != 3:
                raise forms.ValidationError("Please select 3 different security questions.")
        
        return cleaned_data


class VendorShopForm(SignupForm):
    """Vendor-only shop form used by the existing-vendor new-shop flow.

    Carries the same fields as the public signup form's vendor section so
    both flows render one shared template.
    """

    _ACCOUNT_ONLY_FIELDS = (
        'first_name', 'last_name', 'password1', 'password2',
        'security_question_1', 'security_answer_1',
        'security_question_2', 'security_answer_2',
        'security_question_3', 'security_answer_3',
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in self._ACCOUNT_ONLY_FIELDS:
            self.fields.pop(name, None)

    # In the existing-vendor flow the shop is linked to an already-verified
    # account, so the same phone/email/bank account that the account already
    # uses must be allowed to be reused. Skip the duplicate checks that the
    # public signup form applies.
    def clean_vendor_phone(self):
        return (self.cleaned_data.get('vendor_phone') or '').strip()

    def clean_vendor_email(self):
        return (self.cleaned_data.get('vendor_email') or '').strip()

    def clean_account_number(self):
        return (self.cleaned_data.get('account_number') or '').strip()

    def clean(self):
        cleaned_data = super().clean()
        # This form always represents a vendor shop, so enforce the same
        # required vendor fields the public signup form enforces when the
        # account type is "vendor".
        for field, label in (
            ('vendor_email', 'business email'),
            ('vendor_phone', 'phone number'),
            ('vendor_shop_name', 'shop name'),
            ('base_state', 'base state'),
            ('base_lga', 'base L.G.A.'),
            ('base_price', 'base delivery price'),
            ('bank_name', 'bank name'),
            ('account_number', 'account number'),
            ('account_holder_name', 'account holder name'),
        ):
            value = cleaned_data.get(field)
            if value is None or (isinstance(value, str) and not value.strip()):
                if field not in self.errors:
                    article = 'An' if label[:1].lower() in 'aeiou' else 'A'
                    self.add_error(field, f'{article} {label} is required to open a shop.')
        return cleaned_data


class OTPVerifyForm(forms.Form):
    """Form to enter OTP code."""
    otp_code = forms.CharField(
        max_length=6,
        min_length=6,
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg text-center letter-spacing-wide',
            'placeholder': '000000',
            'maxlength': '6',
            'inputmode': 'numeric',
            'pattern': '[0-9]*',
            'autocomplete': 'one-time-code',
            'style': 'font-size: 1.5rem; letter-spacing: 0.5rem;'
        })
    )
    
    def clean_otp_code(self):
        code = self.cleaned_data.get('otp_code')
        if not code.isdigit():
            raise forms.ValidationError("OTP must contain only numbers.")
        return code





class AccountRecoveryForm(forms.Form):
    """Form for recovering account using security questions."""
    username = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': 'Enter your username',
            'autofocus': True
        })
    )
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .models import SecurityQuestion
        questions = SecurityQuestion.objects.all().order_by('question_key')
        for q in questions:
            self.fields[f'answer_{q.id}'] = forms.CharField(
                label=q.question_text,
                max_length=255,
                required=False,
                widget=forms.TextInput(attrs={
                    'class': 'form-control form-control-lg',
                    'placeholder': 'Your answer',
                    'data-question-id': q.id
                })
            )
    
    def clean_username(self):
        username = self.cleaned_data.get('username')
        if not username:
            raise forms.ValidationError("Please enter your username.")
        return username.strip()
    
    def clean(self):
        cleaned_data = super().clean()
        from .models import SecurityQuestion, SecurityAnswer, CustomUser
        
        username = cleaned_data.get('username')
        if not username:
            return cleaned_data
        
        try:
            user = CustomUser.objects.get(username__iexact=username)
            security_answers = SecurityAnswer.objects.filter(user=user)
            
            if not security_answers.exists():
                raise forms.ValidationError("No security questions found for this account.")
            
            answers = {}
            for sa in security_answers:
                answer_key = f'answer_{sa.question.id}'
                provided = self.data.get(answer_key, '').strip().lower()
                answers[answer_key] = provided
                if not provided:
                    raise forms.ValidationError("Please answer all security questions.")
            
            cleaned_data['answers'] = answers
            cleaned_data['user'] = user
        except CustomUser.DoesNotExist:
            pass
        
        return cleaned_data
