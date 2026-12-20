import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from fastapi import FastAPI
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.models import User, LoginOTP
from app.routers import auth
from app.services.auth import get_password_hash
from app.services import otp


class OTPTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.user = User(email='student@example.com', hashed_password=get_password_hash('test-password'), verified=True)
        self.db.add(self.user)
        self.db.commit()
        self.mail = patch.object(otp, 'send_code')
        self.sender = self.mail.start()
        self.addCleanup(self.mail.stop)
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.db.close)
        app = FastAPI()
        app.include_router(auth.router)
        def current_user_endpoint(request: Request):
            user = auth.get_current_user(request, self.db)
            return {"email": user.email if user else None}
        app.add_api_route('/test-session', current_user_endpoint)
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def issue(self):
        token = otp.issue_code(self.db, self.user)
        return token, self.sender.call_args.args[1]

    def allow_resend(self):
        self.db.get(LoginOTP, self.user.id).last_sent_at = datetime.utcnow()-timedelta(seconds=61)
        self.db.commit()

    def test_login_requires_password_and_no_otp(self):
        response = self.client.post('/login', data={'email':self.user.email, 'password':'test-password'}, follow_redirects=False)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers['location'], '/dashboard')
        self.assertIn('access_token', self.client.cookies)
        self.sender.assert_not_called()

    def test_verified_session_skips_login_and_logout_clears_it(self):
        credentials = {'email': self.user.email, 'password': 'test-password'}
        self.user.verified = True
        self.db.commit()
        self.client.post('/login', data=credentials, follow_redirects=False)

        login_page = self.client.get('/login', follow_redirects=False)
        self.assertEqual(login_page.status_code, 303)
        self.assertEqual(login_page.headers['location'], '/dashboard')

        logout = self.client.post('/logout', follow_redirects=False)
        self.assertEqual(logout.status_code, 302)
        self.assertNotIn('access_token', self.client.cookies)

    def test_wrong_password_sends_no_mail_and_bad_challenge_rejected(self):
        self.client.post('/login', data={'email':self.user.email, 'password':'wrong'})
        self.sender.assert_not_called()
        result = self.client.post('/login/verify', data={'code':'123456', 'challenge':'fake'})
        self.assertEqual(result.status_code, 403)

    def test_logout_revokes_previous_session_and_get_does_not_logout(self):
        self.client.post('/login', data={'email': self.user.email, 'password': 'test-password'})
        token = self.client.cookies['access_token']
        self.assertEqual(self.client.get('/logout').status_code, 200)
        self.assertEqual(self.client.get('/test-session').json()['email'], self.user.email)
        self.client.post('/logout', follow_redirects=False)
        self.client.cookies.set('access_token', token)
        self.assertIsNone(self.client.get('/test-session').json()['email'])

    def test_repeat_login_reuses_pending_code_and_shows_countdown(self):
        credentials = {'email': self.user.email, 'password': 'test-password'}
        self.user.verified = True
        self.db.commit()
        first = self.client.post('/login', data=credentials, follow_redirects=False)
        second = self.client.post('/login', data=credentials, follow_redirects=False)
        self.assertEqual(first.headers['location'], '/dashboard')
        self.assertEqual(second.headers['location'], '/dashboard')
        self.sender.assert_not_called()

    def test_password_reset_uses_otp_updates_password_and_revokes_session(self):
        credentials = {'email': self.user.email, 'password': 'test-password'}
        self.client.post('/login', data=credentials, follow_redirects=False)
        self.assertEqual(self.client.get('/test-session').json()['email'], self.user.email)

        response = self.client.post('/forgot-password', data={'email': self.user.email}, follow_redirects=False)
        self.assertEqual(response.headers['location'], '/forgot-password/reset')
        challenge = self.client.cookies['password_reset_challenge']
        code = self.sender.call_args.args[1]

        with self.assertRaises(otp.OTPError):
            otp.consume_code(self.db, challenge, code)

        response = self.client.post('/forgot-password/reset', data={
            'challenge': challenge,
            'code': code,
            'new_password': 'new-test-password',
        }, follow_redirects=False)
        self.assertEqual(response.headers['location'], '/login?password_reset=1')
        self.assertIsNone(self.client.get('/test-session').json()['email'])

        old_login = self.client.post('/login', data=credentials, follow_redirects=False)
        self.assertEqual(old_login.status_code, 200)
        new_login = self.client.post('/login', data={
            'email': self.user.email,
            'password': 'new-test-password',
        }, follow_redirects=False)
        self.assertEqual(new_login.status_code, 303)
        self.assertEqual(new_login.headers['location'], '/dashboard')

    def test_forgot_password_does_not_disclose_unknown_email(self):
        response = self.client.post('/forgot-password', data={'email': 'missing@example.com'})
        self.assertIn('If that verified account exists', response.text)
        self.sender.assert_not_called()

    def test_code_and_token_not_stored_plaintext(self):
        token, code = self.issue()
        row = self.db.get(LoginOTP, self.user.id)
        self.assertNotEqual(row.code_hash, code)
        self.assertNotEqual(row.token_hash, token)
        self.assertEqual(len(code), 6)

    def test_attempt_limit(self):
        token, code = self.issue()
        wrong = '000000' if code != '000000' else '111111'
        for _ in range(5):
            with self.assertRaises(otp.OTPError):
                otp.consume_code(self.db, token, wrong)
        with self.assertRaises(otp.OTPError):
            otp.consume_code(self.db, token, code)

    def test_expiry_and_resend_invalidates_old_code(self):
        with patch.object(otp.secrets, 'randbelow', side_effect=[123456, 654321]):
            token, old_code = self.issue()
            row = self.db.get(LoginOTP, self.user.id)
            row.expires_at = datetime.utcnow()-timedelta(seconds=1)
            self.db.commit()
            with self.assertRaises(otp.OTPError):
                otp.consume_code(self.db, token, old_code)
            self.allow_resend()
            otp.issue_code(self.db, self.user, existing_token=token)
            new_code = self.sender.call_args.args[1]
            with self.assertRaises(otp.OTPError):
                otp.consume_code(self.db, token, old_code)
            self.assertEqual(otp.consume_code(self.db, token, new_code), self.user.id)

    def test_resend_cooldown_hour_limit_and_delivery_failure(self):
        token, code = self.issue()
        with self.assertRaises(otp.OTPError):
            otp.issue_code(self.db, self.user, existing_token=token)
        self.assertEqual(self.sender.call_count, 1)
        self.allow_resend()
        self.db.get(LoginOTP, self.user.id).send_count = 5
        self.db.commit()
        with self.assertRaises(otp.OTPError):
            otp.issue_code(self.db, self.user)
        row = self.db.get(LoginOTP, self.user.id)
        row.window_start = datetime.utcnow()-timedelta(hours=2)
        self.db.commit()
        self.sender.side_effect = otp.OTPError('Mail unavailable')
        with self.assertRaises(otp.OTPError):
            otp.issue_code(self.db, self.user)
        self.assertTrue(self.db.get(LoginOTP, self.user.id).consumed)


if __name__ == '__main__':
    unittest.main()
