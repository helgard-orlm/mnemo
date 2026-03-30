"""
User profile API — personal cabinet endpoints.
Every endpoint requires the user to be logged in.

GET  /api/profile/me          — own account info + stats
GET  /api/profile/packs       — own published packs
POST /api/profile/packs/{id}/delete — delete own pack
POST /api/profile/delete-account    — delete own account + packs
"""
from fastapi import APIRouter, Request, Depends, HTTPException
from pydantic import BaseModel

from app.core.auth import require_user_async
from app.core.db import get_db, row_to_dict

router = APIRouter(prefix="/api/profile")


class DeleteAccountRequest(BaseModel):
    confirm: str  # must equal "DELETE"


# ── Me ─────────────────────────────────────────────────────────────────────

@router.get("/me")
async def profile_me(request: Request, user: dict = Depends(require_user_async)):
    async with get_db() as db:
        async with db.execute("""
            SELECT id, github_id, username, avatar_url, email, auth_provider,
                   created_at, tos_accepted, is_admin
            FROM users WHERE github_id=?
        """, [user["github_id"]]) as cur:
            row = row_to_dict(await cur.fetchone())

        async with db.execute("""
            SELECT COUNT(*) FROM packs WHERE author=? AND dead_since IS NULL
        """, [user["username"]]) as cur:
            live_packs = (await cur.fetchone())[0]

        async with db.execute("""
            SELECT COALESCE(SUM(s.downloads_total), 0)
            FROM packs p JOIN pack_stats s ON s.pack_id = p.id
            WHERE p.author=?
        """, [user["username"]]) as cur:
            total_downloads = (await cur.fetchone())[0]

        async with db.execute("""
            SELECT COUNT(*) FROM api_tokens WHERE user_id=? AND revoked=0
        """, [row["id"]]) as cur:
            active_tokens = (await cur.fetchone())[0]

    return {
        **row,
        "live_packs": live_packs,
        "total_downloads": total_downloads,
        "active_tokens": active_tokens,
    }


# ── Packs ──────────────────────────────────────────────────────────────────

@router.get("/packs")
async def profile_packs(request: Request, user: dict = Depends(require_user_async)):
    async with get_db() as db:
        async with db.execute("""
            SELECT p.id, p.name, p.version, p.description, p.category,
                   p.published_at, p.dead_since, p.bt_magnet, p.torrent_expires_at,
                   m.status as mod_status, m.summary as mod_summary,
                   COALESCE(s.downloads_total, 0) as downloads,
                   COALESCE(s.rating_avg, 0.0) as rating_avg,
                   COALESCE(s.rating_count, 0) as rating_count
            FROM packs p
            LEFT JOIN moderation m ON m.pack_id = p.id
            LEFT JOIN pack_stats s ON s.pack_id = p.id
            WHERE p.author=?
            ORDER BY p.published_at DESC
        """, [user["username"]]) as cur:
            packs = [row_to_dict(r) for r in await cur.fetchall()]

    return {"packs": packs, "total": len(packs)}


@router.post("/packs/{pack_id}/delete")
async def profile_delete_pack(pack_id: int, request: Request, user: dict = Depends(require_user_async)):
    async with get_db() as db:
        async with db.execute(
            "SELECT id, name, author FROM packs WHERE id=?", [pack_id]
        ) as cur:
            row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "Pack not found")
        if row["author"] != user["username"]:
            raise HTTPException(403, "You don't own this pack")
        await db.execute("DELETE FROM packs WHERE id=?", [pack_id])
        await db.commit()
    return {"status": "deleted", "pack_id": pack_id, "name": row["name"]}


# ── Account ────────────────────────────────────────────────────────────────

@router.post("/delete-account")
async def profile_delete_account(body: DeleteAccountRequest, request: Request,
                                  user: dict = Depends(require_user_async)):
    if body.confirm != "DELETE":
        raise HTTPException(400, "Confirmation must be the string DELETE")
    async with get_db() as db:
        async with db.execute("SELECT id, is_admin FROM users WHERE github_id=?", [user["github_id"]]) as cur:
            row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "User not found")
        if row["is_admin"]:
            raise HTTPException(403, "Admin account cannot be self-deleted")
        user_id = row["id"]
        # Cascade: packs, api_tokens, ratings
        await db.execute("DELETE FROM packs WHERE author=?", [user["username"]])
        await db.execute("DELETE FROM api_tokens WHERE user_id=?", [user_id])
        await db.execute("DELETE FROM ratings WHERE author=?", [user["username"]])
        await db.execute("DELETE FROM users WHERE id=?", [user_id])
        await db.commit()

    from fastapi.responses import JSONResponse
    resp = JSONResponse({"status": "deleted"})
    resp.delete_cookie("mnemo_session")
    return resp
