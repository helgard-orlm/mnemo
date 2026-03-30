"""
Email/password registration + magic link login.
No SMTP dependency in MVP — uses token-based magic links logged to console
(or sent via SMTP if configured).

Flow:
  Register: POST /auth/register {email, password, pow_token}
    → creates unverified user
    → sends magic link to email (or logs it)

  Verify:   GET /auth/verify?token=...
    → activates account

  Login:    POST /auth/login {email, password, pow_token}
    → returns session JWT

  Magic:    POST /auth/magic {email, pow_token}
    → sends magic link (passwordless login)
"""

import hashlib
import hmac
import re
import secrets
import smtplib
import time
from email.mime.text import MIMEText
from typing import Optional

import jwt as pyjwt

from app.core.config import cfg

_secret_key = ""
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_PASSWORD_LEN = 128
MIN_PASSWORD_LEN = 8


def init_email_auth(secret_key: str):
    global _secret_key
    _secret_key = secret_key


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000)
    return f"{salt}${h.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt, stored_hash = stored.split("$", 1)
        h = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000)
        return hmac.compare_digest(h.hex(), stored_hash)
    except Exception:
        return False


def make_verify_token(email: str, ttl: int = 3600) -> str:
    return pyjwt.encode(
        {"email_verify": True, "email": email, "exp": int(time.time()) + ttl},
        _secret_key, algorithm="HS256"
    )


def decode_verify_token(token: str) -> Optional[str]:
    try:
        payload = pyjwt.decode(token, _secret_key, algorithms=["HS256"])
        if payload.get("email_verify"):
            return payload["email"]
    except Exception:
        pass
    return None


def make_magic_token(email: str, ttl: int = 900) -> str:
    return pyjwt.encode(
        {"magic_login": True, "email": email, "exp": int(time.time()) + ttl,
         "nonce": secrets.token_hex(8)},
        _secret_key, algorithm="HS256"
    )


def decode_magic_token(token: str) -> Optional[str]:
    try:
        payload = pyjwt.decode(token, _secret_key, algorithms=["HS256"])
        if payload.get("magic_login"):
            return payload["email"]
    except Exception:
        pass
    return None


def send_email(to: str, subject: str, body: str) -> bool:
    """Send email via SMTP if configured, otherwise log to console."""
    if not cfg.SMTP_HOST:
        print(f"\n{'='*60}")
        print(f"[EMAIL — no SMTP configured, printing to console]")
        print(f"TO: {to}")
        print(f"SUBJECT: {subject}")
        print(f"BODY:\n{body}")
        print(f"{'='*60}\n")
        return True

    try:
        msg = MIMEText(body, "plain")
        msg["Subject"] = subject
        msg["From"] = cfg.SMTP_FROM
        msg["To"] = to

        with smtplib.SMTP(cfg.SMTP_HOST, cfg.SMTP_PORT) as server:
            if cfg.SMTP_TLS:
                server.starttls()
            if cfg.SMTP_USER:
                server.login(cfg.SMTP_USER, cfg.SMTP_PASS)
            server.sendmail(cfg.SMTP_FROM, [to], msg.as_string())
        return True
    except Exception as e:
        print(f"[EMAIL ERROR] {e}")
        return False


def send_verify_email(email: str, base_url: str) -> str:
    token = make_verify_token(email)
    link = f"{base_url}/auth/verify?token={token}"
    body = f"""Welcome to Mnemo!

Click this link to verify your email address:
{link}

This link expires in 1 hour.

If you didn't register, ignore this email.
"""
    send_email(email, "Verify your Mnemo account", body)
    return token  # returned so console/test can use it


def send_magic_email(email: str, base_url: str) -> str:
    token = make_magic_token(email)
    link = f"{base_url}/auth/magic-verify?token={token}"
    body = f"""Mnemo login link

Click to log in (valid 15 minutes):
{link}

If you didn't request this, ignore this email.
"""
    send_email(email, "Your Mnemo login link", body)
    return token
