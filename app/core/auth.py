"""
GitHub OAuth2 + JWT session tokens + API token auth.
No Authentik, no external deps beyond PyJWT + httpx.
"""
import json
import time
import secrets
import urllib.request
import urllib.parse
import urllib.error
from typing import Optional

import jwt as pyjwt
from fastapi import Request, HTTPException, Depends
from fastapi.responses import RedirectResponse

# Loaded from env at startup (see config.py)
_config = {}


def init_auth(github_client_id: str, github_client_secret: str, secret_key: str, base_url: str):
    _config.update({
        "client_id": github_client_id,
        "client_secret": github_client_secret,
        "secret_key": secret_key,
        "base_url": base_url.rstrip("/"),
    })


def github_oauth_url(state: str = "") -> str:
    params = urllib.parse.urlencode({
        "client_id": _config["client_id"],
        "redirect_uri": f"{_config['base_url']}/auth/callback",
        "scope": "read:user",
        "state": state,
    })
    return f"https://github.com/login/oauth/authorize?{params}"


def exchange_code(code: str) -> dict:
    """Exchange GitHub OAuth code for access token, then fetch user info."""
    # Step 1: Get access token
    payload = urllib.parse.urlencode({
        "client_id": _config["client_id"],
        "client_secret": _config["client_secret"],
        "code": code,
    }).encode()
    req = urllib.request.Request(
        "https://github.com/login/oauth/access_token",
        data=payload,
        headers={"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"},
        method="POST"
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        token_data = json.loads(r.read())

    access_token = token_data.get("access_token")
    if not access_token:
        raise HTTPException(status_code=400, detail="GitHub OAuth failed: no access token")

    # Step 2: Fetch user info
    req2 = urllib.request.Request(
        "https://api.github.com/user",
        headers={"Authorization": f"Bearer {access_token}", "User-Agent": "Mnemo-Tracker/1.0"}
    )
    with urllib.request.urlopen(req2, timeout=15) as r:
        user = json.loads(r.read())

    return {
        "github_id": str(user["id"]),
        "username": user["login"],
        "avatar_url": user.get("avatar_url", ""),
    }


def create_jwt(user_data: dict, ttl_hours: int = 24 * 7) -> str:
    payload = {
        **user_data,
        "exp": int(time.time()) + ttl_hours * 3600,
        "iat": int(time.time()),
    }
    return pyjwt.encode(payload, _config["secret_key"], algorithm="HS256")


def decode_jwt(token: str) -> Optional[dict]:
    try:
        return pyjwt.decode(token, _config["secret_key"], algorithms=["HS256"])
    except pyjwt.ExpiredSignatureError:
        return None
    except pyjwt.InvalidTokenError:
        return None


def generate_api_token() -> str:
    """Generate a new API token: mnemo_<40 random hex chars>."""
    return "mnemo_" + secrets.token_hex(20)


def get_current_user(request: Request) -> Optional[dict]:
    token = request.cookies.get("mnemo_session")
    if not token:
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            token = auth[7:]
    if not token:
        return None
    # If it looks like an API token (mnemo_ prefix), skip JWT decode —
    # must be resolved async. Return a sentinel so callers know to call
    # get_current_user_async instead.
    if token.startswith("mnemo_"):
        return {"_api_token": token}
    return decode_jwt(token)


async def get_current_user_async(request: Request) -> Optional[dict]:
    """Full async version: resolves both JWT and API tokens via DB lookup."""
    from app.core.db import get_db
    token = request.cookies.get("mnemo_session")
    if not token:
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            token = auth[7:]
    if not token:
        return None
    # API token path
    if token.startswith("mnemo_"):
        async with get_db() as db:
            async with db.execute("""
                SELECT u.id, u.github_id, u.username, u.avatar_url, u.is_banned,
                       u.tos_accepted, u.is_admin, t.id as token_id
                FROM api_tokens t
                JOIN users u ON u.id = t.user_id
                WHERE t.token=? AND t.revoked=0
            """, [token]) as cur:
                row = await cur.fetchone()
        if not row:
            return None
        if row["is_banned"]:
            return None
        # Update last_used
        async with get_db() as db:
            await db.execute(
                "UPDATE api_tokens SET last_used=CURRENT_TIMESTAMP WHERE token=?",
                [token]
            )
            await db.commit()
        return {
            "github_id": row["github_id"],
            "username": row["username"],
            "avatar_url": row["avatar_url"] or "",
            "tos_accepted": row["tos_accepted"],
            "is_admin": bool(row["is_admin"]),
            "auth_via": "api_token",
        }
    # JWT path
    return decode_jwt(token)


async def require_admin(request: Request) -> dict:
    """Async dependency — requires the user to be an admin (is_admin=1 in DB)."""
    user = await get_current_user_async(request)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    if not user.get("is_admin"):
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


def require_user(request: Request) -> dict:
    user = get_current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user


async def require_user_async(request: Request) -> dict:
    """Async require_user — supports both JWT and API tokens."""
    user = await get_current_user_async(request)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user
