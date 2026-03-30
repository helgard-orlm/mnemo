"""
GitHub OAuth endpoints + session management.
"""
import secrets
from fastapi import APIRouter, Request, HTTPException, Form
from fastapi.responses import RedirectResponse, JSONResponse

from app.core.auth import github_oauth_url, exchange_code, create_jwt, get_current_user, get_current_user_async
from app.core.db import get_db
from app.core.config import cfg

router = APIRouter(prefix="/auth")

# Simple in-memory state store (good enough for single-instance MVP)
_pending_states: dict[str, str] = {}


@router.get("/login")
async def login(request: Request, next: str = "/"):
    state = secrets.token_urlsafe(16)
    _pending_states[state] = next
    # Cleanup old states (keep max 100)
    if len(_pending_states) > 100:
        oldest = list(_pending_states.keys())[0]
        del _pending_states[oldest]
    return RedirectResponse(github_oauth_url(state))


@router.get("/callback")
async def callback(request: Request, code: str = "", state: str = "", error: str = ""):
    if error:
        raise HTTPException(400, f"GitHub OAuth error: {error}")
    if not code:
        raise HTTPException(400, "Missing code")

    next_url = _pending_states.pop(state, "/")

    # Exchange code for user info
    try:
        user_info = exchange_code(code)
    except Exception as e:
        raise HTTPException(400, f"OAuth exchange failed: {e}")

    # Auto-grant admin flag based on ADMIN_GITHUB env
    is_admin = 1 if user_info["username"].lower() == cfg.ADMIN_GITHUB.lower() else 0

    # Upsert user in DB
    async with get_db() as db:
        await db.execute("""
            INSERT INTO users (github_id, username, avatar_url, is_admin)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(github_id) DO UPDATE SET
                username=excluded.username,
                avatar_url=excluded.avatar_url,
                is_admin=excluded.is_admin
        """, [user_info["github_id"], user_info["username"], user_info["avatar_url"], is_admin])
        await db.commit()

        async with db.execute("SELECT is_banned, tos_accepted FROM users WHERE github_id=?", [user_info["github_id"]]) as cur:
            row = await cur.fetchone()
        if row and row["is_banned"]:
            raise HTTPException(403, "Account suspended")

    user_info["is_admin"] = bool(is_admin)
    token = create_jwt(user_info)
    resp = RedirectResponse(next_url, status_code=302)
    resp.set_cookie(
        "mnemo_session", token,
        httponly=True, secure=True, samesite="lax",
        max_age=7 * 24 * 3600
    )
    return resp


@router.post("/accept-tos")
async def accept_tos(request: Request, next: str = Form(default="/publish")):
    """User accepts ToS — mark in DB and redirect to next page."""
    user = get_current_user(request)
    if not user:
        return RedirectResponse("/login", status_code=302)
    async with get_db() as db:
        await db.execute(
            "UPDATE users SET tos_accepted=1, tos_accepted_at=CURRENT_TIMESTAMP WHERE github_id=?",
            [user["github_id"]]
        )
        await db.commit()
    return RedirectResponse(next, status_code=302)


@router.get("/logout")
async def logout():
    resp = RedirectResponse("/", status_code=302)
    resp.delete_cookie("mnemo_session")
    return resp


@router.get("/me")
async def me(request: Request):
    user = await get_current_user_async(request)
    if not user:
        raise HTTPException(401, "Not authenticated")
    return {"username": user["username"], "avatar_url": user.get("avatar_url", "")}
