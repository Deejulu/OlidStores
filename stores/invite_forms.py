"""Forms for the admin-initiated vendor creation flow."""

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from users.models import SecurityQuestion


User = get_user_model()


class AdminCreateVendorForm(forms.Form):
	"""Admin creates a vendor account directly: username, email, password, shop name.

	The admin does NOT set security questions or bank details — those are left
	for the vendor to fill in on their first login. The account is created with
	``is_admin_created=True`` so the login flow can redirect to the setup page.
	"""

	username = forms.CharField(
		max_length=150,
		label='Username',
		widget=forms.TextInput(attrs={
			'class': 'form-control',
			'placeholder': 'vendorname',
		}),
	)
	email = forms.EmailField(
		label='Vendor email',
		widget=forms.EmailInput(attrs={
			'class': 'form-control',
			'placeholder': 'vendor@example.com',
		}),
	)
	password1 = forms.CharField(
		widget=forms.PasswordInput(attrs={
			'class': 'form-control',
			'placeholder': 'Enter a password for the vendor',
		}),
		label='Password (temporary — vendor can change it later)',
	)
	password2 = forms.CharField(
		widget=forms.PasswordInput(attrs={
			'class': 'form-control',
			'placeholder': 'Confirm password',
		}),
	)
	shop_name = forms.CharField(
		max_length=120,
		label='Shop name',
		widget=forms.TextInput(attrs={
			'class': 'form-control',
			'placeholder': 'The name of this vendor\'s shop',
		}),
	)

	def clean_username(self):
		username = self.cleaned_data['username'].strip().lower()
		if User.objects.filter(username__iexact=username).exists():
			raise forms.ValidationError('That username is already taken.')
		return username

	def clean_email(self):
		email = self.cleaned_data['email'].strip().lower()
		if User.objects.filter(email__iexact=email).exists():
			raise forms.ValidationError('A user with that email already exists.')
		return email

	def clean(self):
		cleaned = super().clean()
		p1 = cleaned.get('password1')
		p2 = cleaned.get('password2')
		if p1 and p2 and p1 != p2:
			self.add_error('password2', 'Passwords do not match.')
		if p1 and len(p1) < 8:
			self.add_error('password1', 'Password must be at least 8 characters.')
		return cleaned


class VendorSecurityQuestionsForm(forms.Form):
	"""First-login setup: the admin-created vendor sets their 3 security questions."""

	question_1 = forms.ChoiceField(
		label='Security question 1',
		widget=forms.Select(attrs={'class': 'form-control'}),
	)
	answer_1 = forms.CharField(
		max_length=200,
		label='Answer 1',
		widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Your answer'}),
	)
	question_2 = forms.ChoiceField(
		label='Security question 2',
		widget=forms.Select(attrs={'class': 'form-control'}),
	)
	answer_2 = forms.CharField(
		max_length=200,
		label='Answer 2',
		widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Your answer'}),
	)
	question_3 = forms.ChoiceField(
		label='Security question 3',
		widget=forms.Select(attrs={'class': 'form-control'}),
	)
	answer_3 = forms.CharField(
		max_length=200,
		label='Answer 3',
		widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Your answer'}),
	)

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		choices = [
			(q.question_key, q.question_text)
			for q in SecurityQuestion.objects.all()
		]
		for field_name in ('question_1', 'question_2', 'question_3'):
			self.fields[field_name].choices = [('', '--- Select a question ---')] + choices

	def clean(self):
		cleaned = super().clean()
		q1 = cleaned.get('question_1')
		q2 = cleaned.get('question_2')
		q3 = cleaned.get('question_3')
		if q1 and q2 and q3:
			if len({q1, q2, q3}) < 3:
				raise forms.ValidationError('Please select 3 different security questions.')
		return cleaned

	def save(self, user):
		"""Store the questions+answers on *user* (hashed answers)."""
		from django.contrib.auth.hashers import make_password
		for i in (1, 2, 3):
			q_id = self.cleaned_data.get(f'question_{i}')
			answer = self.cleaned_data.get(f'answer_{i}')
			if q_id and answer:
				question = SecurityQuestion.objects.get(id=q_id)
				user.security_answers.create(
					question=question,
					answer_hash=make_password(answer.strip().lower()),
				)


class VendorBankDetailsForm(forms.Form):
	"""First-login setup: the admin-created vendor enters their bank details.

	These go onto the Store model (never through the admin).
	"""

	bank_name = forms.CharField(
		max_length=100,
		label='Bank name',
		widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Access Bank'}),
	)
	account_number = forms.CharField(
		max_length=20,
		label='Account number',
		widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': '1234567890'}),
	)
	account_holder_name = forms.CharField(
		max_length=120,
		label='Account holder name',
		widget=forms.TextInput(attrs={'class': 'form-control'}),
	)

	def clean_account_number(self):
		num = self.cleaned_data['account_number'].strip()
		if not num.isdigit():
			raise forms.ValidationError('Account number must be digits only.')
		return num
