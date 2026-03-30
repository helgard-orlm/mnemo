"""
Email/password + magic link authentication endpoints.
"""
import re
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel

from app.core.db import get_db
from app.core.auth import create_jwt
from app.core.pow import check_pow_pass
from app.core.email_auth import (
    EMAIL_RE, MIN_PASSWORD_LEN, MAX_PASSWORD_LEN,
    hash_password, verify_password,
    decode_verify_token, decode_magic_token,
    send_verify_email, send_magic_email,
)
from app.core.config import cfg

router = APIRouter(prefix="/auth")


# ── Register ──────────────────────────────────────────────────────────────────

class RegisterRequest(BaseModel):
    email: str
    password: str
    pow_pass: str  # from POST /api/pow/verify


@router.post("/register")
async def register(body: RegisterRequest):
    # 1. Verify PoW pass
    if not check_pow_pass(body.pow_pass):
        raise HTTPException(403, "Valid PoW pass required. Solve /api/pow/challenge first.")

    # 2. Validate email
    if not EMAIL_RE.match(body.email):
        raise HTTPException(400, "Invalid email address")

    email = body.email.lower().strip()

    # 3. Validate password
    if len(body.password) < MIN_PASSWORD_LEN:
        raise HTTPException(400, f"Password must be at least {MIN_PASSWORD_LEN} characters")
    if len(body.password) > MAX_PASSWORD_LEN:
        raise HTTPException(400, "Password too long")

    # 4. Check not already registered
    async with get_db() as db:
        async with db.execute(
            "SELECT id, email_verified FROM users WHERE email=?", [email]
        ) as cur:
            existing = await cur.fetchone()

        if existing:
            if existing["email_verified"]:
                raise HTTPException(409, "Email already registered")
            else:
                # Re-send verification email
                send_verify_email(email, cfg.BASE_URL)
                return {"ok": True, "message": "Verification email re-sent. Check your inbox."}

        # 5. Create unverified user
        pw_hash = hash_password(body.password)
        await db.execute("""
            INSERT INTO users (email, password_hash, email_verified, auth_provider)
            VALUES (?, ?, 0, 'email')
        """, [email, pw_hash])
        await db.commit()

    # 6. Send verification email
    send_verify_email(email, cfg.BASE_URL)
    return {
        "ok": True,
        "message": "Registered. Check your email to verify your account.",
        "email": email,
    }


# ── Verify email ──────────────────────────────────────────────────────────────

@router.get("/verify")
async def verify_email(token: str):
    email = decode_verify_token(token)
    if not email:
        raise HTTPException(400, "Invalid or expired verification link")

    async with get_db() as db:
        async with db.execute("SELECT id FROM users WHERE email=?", [email]) as cur:
            row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "User not found")

        await db.execute(
            "UPDATE users SET email_verified=1 WHERE email=?", [email]
        )
        await db.commit()

    resp = RedirectResponse("/?verified=1", status_code=302)
    return resp


# ── Login ─────────────────────────────────────────────────────────────────────

class LoginRequest(BaseModel):
    email: str
    password: str
    pow_pass: str


@router.post("/login/email")
async def login_email(body: LoginRequest):
    if not check_pow_pass(body.pow_pass):
        raise HTTPException(403, "Valid PoW pass required")

    email = body.email.lower().strip()

    async with get_db() as db:
        async with db.execute(
            "SELECT id, username, password_hash, email_verified, is_banned FROM users WHERE email=?",
            [email]
        ) as cur:
            user = await cur.fetchone()

    if not user:
        raise HTTPException(401, "Invalid email or password")
    if user["is_banned"]:
        raise HTTPException(403, "Account suspended")
    if not user["email_verified"]:
        raise HTTPException(403, "Email not verified. Check your inbox.")
    if not verify_password(body.password, user["password_hash"] or ""):
        raise HTTPException(401, "Invalid email or password")

    token = create_jwt({
        "user_id": user["id"],
        "username": user["username"] or email.split("@")[0],
        "email": email,
        "auth_provider": "email",
    })
    resp = HTMLResponse(content='{"ok": true}', status_code=200)
    resp.set_cookie(
        "mnemo_session", token,
        httponly=True, secure=True, samesite="lax",
        max_age=7 * 24 * 3600
    )
    return resp


# ── Magic link ────────────────────────────────────────────────────────────────

class MagicRequest(BaseModel):
    email: str
    pow_pass: str


@router.post("/magic")
async def magic_send(body: MagicRequest):
    if not check_pow_pass(body.pow_pass):
        raise HTTPException(403, "Valid PoW pass required")

    email = body.email.lower().strip()
    if not EMAIL_RE.match(email):
        raise HTTPException(400, "Invalid email")

    # Check user exists (don't reveal if they don't)
    async with get_db() as db:
        async with db.execute(
            "SELECT id FROM users WHERE email=? AND email_verified=1", [email]
        ) as cur:
            row = await cur.fetchone()

    # Always return success to prevent email enumeration
    if row:
        send_magic_email(email, cfg.BASE_URL)

    return {"ok": True, "message": "If this email is registered, you'll receive a login link."}


@router.get("/magic-verify")
async def magic_verify(token: str):
    email = decode_magic_token(token)
    if not email:
        raise HTTPException(400, "Invalid or expired magic link")

    async with get_db() as db:
        async with db.execute(
            "SELECT id, username, is_banned FROM users WHERE email=? AND email_verified=1",
            [email]
        ) as cur:
            user = await cur.fetchone()

    if not user:
        raise HTTPException(404, "User not found or not verified")
    if user["is_banned"]:
        raise HTTPException(403, "Account suspended")

    jwt_token = create_jwt({
        "user_id": user["id"],
        "username": user["username"] or email.split("@")[0],
        "email": email,
        "auth_provider": "email",
    })
    resp = RedirectResponse("/", status_code=302)
    resp.set_cookie(
        "mnemo_session", jwt_token,
        httponly=True, secure=True, samesite="lax",
        max_age=7 * 24 * 3600
    )
    return resp
