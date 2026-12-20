import hashlib
import hmac
import logging
import os
import math
from pathlib import Path
import secrets
import smtplib
from email.message import EmailMessage
from email.utils import formataddr
from datetime import datetime, timedelta

from dotenv import dotenv_values
from sqlalchemy.exc import IntegrityError
from pymongo.errors import DuplicateKeyError

from ..models import LoginOTP
from ..mongo import MongoStore
from .auth import SECRET_KEY

ROOT = Path(__file__).resolve().parents[2]
OTP_SECONDS = 300
MAX_ATTEMPTS = 5
RESEND_SECONDS = 60
MAX_SENDS_PER_HOUR = 5


class OTPError(Exception):
    def __init__(self, message, retry_after=0):
        super().__init__(message)
        self.retry_after = retry_after


def resend_wait(row):
    if not row:
        return 0
    now = datetime.utcnow()
    wait = RESEND_SECONDS - (now - row.last_sent_at).total_seconds()
    if row.send_count >= MAX_SENDS_PER_HOUR:
        wait = max(wait, (row.window_start + timedelta(hours=1) - now).total_seconds())
    return max(0, math.ceil(wait))


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def code_hash(token, code):
    return hmac.new(SECRET_KEY.encode(), f'{token}:{code}'.encode(), hashlib.sha256).hexdigest()


def mail_environment():
    env = os.environ.copy()
    config = dotenv_values(ROOT / '.env')
    for name in ('SMTP_USER', 'SMTP_PASSWORD', 'MAIL_FROM_NAME'):
        value = env.get(name) or config.get(name)
        if value:
            env[name] = value
    return env


def send_code(email, code):
    env = mail_environment()
    username, password = env.get('SMTP_USER'), env.get('SMTP_PASSWORD')
    if not username or not password:
        raise OTPError('Email service is not configured. Please try again later.')
    message = EmailMessage()
    message['From'] = formataddr((env.get('MAIL_FROM_NAME') or 'MP BURST', username))
    message['To'] = email
    message['Subject'] = 'MP BURST - Login verification code'
    message.set_content(
        f'Your MP BURST login code is {code}.\n\n'
        'This code expires in 5 minutes and can be used once. Do not share it.\n'
        'If you did not request this login, you can ignore this email.'
    )
    message.add_alternative(
        '<div style="font-family:Arial,sans-serif;max-width:480px;margin:auto;padding:24px">'
        '<h1>MP BURST</h1><h2>Verify your login</h2>'
        '<p>Enter this code to finish signing in:</p>'
        f'<p style="font-size:32px;letter-spacing:6px;font-weight:bold">{code}</p>'
        '<p>Expires in <strong>5 minutes</strong>. Use it once and do not share it.</p>'
        '<p>If you did not request this login, you can ignore this email.</p></div>', subtype='html')
    try:
        with smtplib.SMTP_SSL(env.get('SMTP_HOST', 'smtp.gmail.com'),
                              int(env.get('SMTP_PORT', '465')), timeout=20) as server:
            server.login(username, password)
            server.send_message(message)
    except Exception as exc:
        logging.getLogger(__name__).warning('OTP mail failed: %s', type(exc).__name__)
        raise OTPError('Unable to send your code right now. Please try again in a minute.') from None


def issue_code(db, user, existing_token=None, purpose="registration"):
    now = datetime.utcnow()
    row = db.get(LoginOTP, user.id)
    if existing_token and (
        not row
        or row.consumed
        or row.token_hash != token_hash(existing_token)
        or getattr(row, "purpose", "registration") != purpose
    ):
        raise OTPError('Your login request is no longer valid. Sign in again.')
    if row and (now - row.last_sent_at).total_seconds() < RESEND_SECONDS:
        raise OTPError(f'Please wait {resend_wait(row)} seconds before requesting another code.', resend_wait(row))
    same_window = row and now < row.window_start + timedelta(hours=1)
    if same_window and row.send_count >= MAX_SENDS_PER_HOUR:
        raise OTPError(f'Too many verification emails. Try again in {resend_wait(row)} seconds.', resend_wait(row))
    token = existing_token or secrets.token_urlsafe(32)
    code = f'{secrets.randbelow(1000000):06d}'
    values = dict(token_hash=token_hash(token), code_hash=code_hash(token, code),
                  expires_at=now + timedelta(seconds=OTP_SECONDS), last_sent_at=now,
                  window_start=row.window_start if same_window else now,
                  send_count=row.send_count + 1 if same_window else 1,
                  attempts=0, consumed=False, purpose=purpose)
    # Reserve the send before contacting SMTP, also enforcing limits on concurrent requests.
    if isinstance(db, MongoStore):
        # This read and write share a transaction. Concurrent sends conflict on the user ID.
        if row:
            for key, value in values.items():
                setattr(row, key, value)
        else:
            try:
                db.add(LoginOTP(user_id=user.id, **values))
            except DuplicateKeyError:
                db.rollback()
                raise OTPError('Another login request is in progress. Please wait a minute.') from None
    elif row:
        changed = db.query(LoginOTP).filter_by(user_id=user.id, last_sent_at=row.last_sent_at).update(values)
        if changed != 1:
            db.rollback()
            raise OTPError('Another login request is in progress. Please wait a minute.')
    else:
        db.add(LoginOTP(user_id=user.id, **values))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise OTPError('Another login request is in progress. Please wait a minute.') from None
    try:
        send_code(user.email, code)
    except OTPError:
        if isinstance(db, MongoStore):
            db.db.login_otps.update_one({'_id': user.id, 'code_hash': values['code_hash']},
                                        {'$set': {'consumed': True}}, session=db.tx)
        else:
            db.query(LoginOTP).filter_by(user_id=user.id, code_hash=values['code_hash']).update({'consumed': True})
        db.commit()
        raise
    return token


def consume_code(db, token, code, purpose="registration"):
    now = datetime.utcnow()
    hashed_token = token_hash(token)
    if isinstance(db, MongoStore):
        row = next(iter(db.find(LoginOTP, {"token_hash": hashed_token, "purpose": purpose, "consumed": False,
            "expires_at": {"$gt": now}, "attempts": {"$lt": MAX_ATTEMPTS}}, limit=1)), None)
        if not row:
            db.rollback()
            raise OTPError('This code expired or reached its attempt limit. Request a new code.')
        row.attempts += 1
        row.consumed = hmac.compare_digest(row.code_hash, code_hash(token, code))
        db.commit()
        if not row.consumed:
            raise OTPError('Incorrect code. Please try again (maximum 5 attempts per code).')
        return row.user_id
    # Increment atomically so concurrent invalid submissions cannot bypass the limit.
    active = db.query(LoginOTP).filter(
        LoginOTP.token_hash == hashed_token, LoginOTP.consumed.is_(False),
        LoginOTP.purpose == purpose,
        LoginOTP.expires_at > now, LoginOTP.attempts < MAX_ATTEMPTS,
    )
    if active.update({LoginOTP.attempts: LoginOTP.attempts + 1}) != 1:
        db.rollback()
        raise OTPError('This code expired or reached its attempt limit. Request a new code.')
    row = db.query(LoginOTP).filter_by(token_hash=hashed_token).first()
    valid = hmac.compare_digest(row.code_hash, code_hash(token, code))
    user_id = row.user_id
    if valid:
        row.consumed = True
    db.commit()
    if not valid:
        raise OTPError('Incorrect code. Please try again (maximum 5 attempts per code).')
    return user_id
