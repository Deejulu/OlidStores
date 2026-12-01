from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from .models import CustomUser, SecurityQuestion


def security_payload():
	questions = list(SecurityQuestion.objects.all()[:3])
	if len(questions) < 3:
		for text in ('First pet?', 'First school?', 'Mother\'s maiden name?'):
			SecurityQuestion.objects.get_or_create(question_text=text, defaults={'question_key': text})
		questions = list(SecurityQuestion.objects.all()[:3])
	return {
		'account_type': 'customer',
		'first_name': 'Test',
		'last_name': 'Person',
		'password1': 'password12345',
		'password2': 'password12345',
		'security_question_1': questions[0].pk,
		'security_answer_1': 'answer one',
		'security_question_2': questions[1].pk,
		'security_answer_2': 'answer two',
		'security_question_3': questions[2].pk,
		'security_answer_3': 'answer three',
	}


class SignupPhoneTests(TestCase):
	"""`CustomUser.phone` is UNIQUE.

	A UNIQUE column tolerates repeated NULLs but not a repeated '', so signup
	crashed with "UNIQUE constraint failed: users_customuser.phone" both when
	two people entered the same number and when a second person left it blank.
	"""

	def setUp(self):
		self.client = Client()

	def test_repeated_blank_phone_signups_all_succeed(self):
		for _ in range(3):
			# A fresh client each time: signup logs the new user in, and a signed-in
			# POST short-circuits to a redirect without creating anything.
			resp = Client().post('/accounts/signup/', security_payload())
			self.assertEqual(resp.status_code, 302, 'blank-phone signup should redirect, not 500')
		created = list(CustomUser.objects.values_list('username', 'phone'))
		self.assertEqual(CustomUser.objects.filter(phone__isnull=True).count(), 3, created)
		self.assertEqual(CustomUser.objects.filter(phone='').count(), 0, created)

	def test_duplicate_phone_is_a_form_error_not_a_500(self):
		CustomUser.objects.create_user(
			username='phone-owner', password='password', phone='+2348012345678',
		)
		payload = security_payload()
		payload['vendor_phone'] = '+2348012345678'
		resp = self.client.post('/accounts/signup/', payload)
		self.assertEqual(resp.status_code, 200)
		self.assertContains(resp, 'already exists with this phone number')

	def test_vendor_signup_stores_and_accepts_a_fresh_phone(self):
		payload = security_payload()
		payload.update({
			'account_type': 'vendor',
			'vendor_email': 'shop@example.com',
			'vendor_phone': '+2348099999999',
			'vendor_social': 'https://instagram.com/shop',
			'vendor_shop_name': 'A Shop',
		})
		resp = self.client.post('/accounts/signup/', payload)
		self.assertEqual(resp.status_code, 302)
		self.assertTrue(CustomUser.objects.filter(phone='+2348099999999').exists())

	def test_customer_phone_is_stored_as_null_not_empty_string(self):
		self.client.post('/accounts/signup/', security_payload())
		user = get_user_model().objects.get(first_name='Test')
		self.assertIsNone(user.phone)