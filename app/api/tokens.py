"""
API token management endpoints.
Users can create/list/revoke API tokens for agent access without OAuth.
"""
from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel
from app.core.auth import get_current_user_async, generate_api_token
from app.core.db import get_db

router = APIRouter(prefix="/api/tokens")


class CreateTokenRequest(BaseModel):
    name: str = ""  # human-readable label, e.g. "Windows Claude"


@router.post("")
async def create_token(request: Request, body: CreateTokenRequest):
    """Create a new API token for the authenticated user."""
    user = await get_current_user_async(request)
    if not user:
        raise HTTPException(401, "Authentication required")

    token = generate_api_token()
    name = (body.name or "API Token")[:64]

    async with get_db() as db:
        # Get user row id
        async with db.execute(
            "SELECT id FROM users WHERE github_id=?", [user["github_id"]]
        ) as cur:
            row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "User not found")

        await db.execute(
            "INSERT INTO api_tokens (user_id, token, name) VALUES (?, ?, ?)",
            [row["id"], token, name]
        )
        await db.commit()

    return {
        "token": token,
        "name": name,
        "note": "Save this token — it will not be shown again.",
    }


@router.get("")
async def list_tokens(request: Request):
    """List all API tokens for the authenticated user (tokens are masked)."""
    user = await get_current_user_async(request)
    if not user:
        raise HTTPException(401, "Authentication required")

    async with get_db() as db:
        async with db.execute(
            "SELECT id FROM users WHERE github_id=?", [user["github_id"]]
        ) as cur:
            row = await cur.fetchone()
        if not row:
            return {"tokens": []}

        async with db.execute("""
            SELECT id, name, created_at, last_used, revoked,
                   substr(token, 1, 12) || '...' as token_preview
            FROM api_tokens
            WHERE user_id=?
            ORDER BY created_at DESC
        """, [row["id"]]) as cur:
            tokens = [dict(r) for r in await cur.fetchall()]

    return {"tokens": tokens}


@router.delete("/{token_id}")
async def revoke_token(request: Request, token_id: int):
    """Revoke an API token by its ID."""
    user = await get_current_user_async(request)
    if not user:
        raise HTTPException(401, "Authentication required")

    async with get_db() as db:
        async with db.execute(
            "SELECT id FROM users WHERE github_id=?", [user["github_id"]]
        ) as cur:
            row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "User not found")

        # Verify the token belongs to this user
        async with db.execute(
            "SELECT id FROM api_tokens WHERE id=? AND user_id=?",
            [token_id, row["id"]]
        ) as cur:
            t = await cur.fetchone()
        if not t:
            raise HTTPException(404, "Token not found")

        await db.execute(
            "UPDATE api_tokens SET revoked=1 WHERE id=?", [token_id]
        )
        await db.commit()

    return {"status": "revoked", "id": token_id}
