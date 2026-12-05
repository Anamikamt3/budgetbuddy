from unittest.mock import patch

from rest_framework.test import APITestCase

from .models import Profile, User
from .tests import make_user


class GoogleLoginTests(APITestCase):
    def sign_in(self, info=None, error=None, credential='fake-token'):
        """Calls the endpoint with Google's answer faked, so no internet is needed."""
        with patch('accounts.views.verify_google_token') as verify:
            if error:
                verify.side_effect = error
            else:
                verify.return_value = info
            body = {'credential': credential} if credential else {}
            return self.client.post('/api/auth/google/', body, format='json')

    def test_new_google_user_is_created_as_a_student(self):
        response = self.sign_in({'email': 'New.Student@gmail.com', 'email_verified': True, 'name': 'New Student'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data['created'])
        user = User.objects.get(email='new.student@gmail.com')
        self.assertEqual(user.role, 'student')
        self.assertFalse(user.has_usable_password())
        self.assertEqual(Profile.objects.get(user=user).full_name, 'New Student')

    def test_the_tokens_work_like_a_normal_login(self):
        response = self.sign_in({'email': 'a@gmail.com', 'email_verified': True, 'name': 'A'})
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
        me = self.client.get('/api/auth/me/')
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.data['email'], 'a@gmail.com')

    def test_an_existing_user_with_the_same_email_is_signed_in(self):
        existing = make_user('anu', email='anu@gmail.com')
        response = self.sign_in({'email': 'ANU@gmail.com', 'email_verified': True, 'name': 'Anu M'})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data['created'])
        self.assertEqual(User.objects.filter(email__iexact='anu@gmail.com').count(), 1)
        existing.refresh_from_db()
        self.assertTrue(existing.has_usable_password())          # their password still works

    def test_username_is_made_unique(self):
        make_user('anu', email='someone.else@example.com')
        self.sign_in({'email': 'anu@gmail.com', 'email_verified': True, 'name': 'Anu'})
        self.assertTrue(User.objects.filter(username='anu1', email='anu@gmail.com').exists())

    def test_unverified_google_email_is_rejected(self):
        response = self.sign_in({'email': 'a@gmail.com', 'email_verified': False, 'name': 'A'})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(User.objects.filter(email='a@gmail.com').exists())

    def test_a_token_that_fails_verification_is_rejected(self):
        response = self.sign_in(error=ValueError('Token expired'))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(User.objects.count(), 0)

    def test_missing_credential_is_rejected(self):
        self.assertEqual(self.sign_in(credential='').status_code, 400)

    def test_a_disabled_account_cannot_sign_in(self):
        user = make_user('anu', email='anu@gmail.com')
        user.is_active = False
        user.save()
        response = self.sign_in({'email': 'anu@gmail.com', 'email_verified': True, 'name': 'Anu'})
        self.assertEqual(response.status_code, 403)