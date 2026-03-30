"""
Admin API — only accessible by users with is_admin=1.
Endpoints:
  GET  /api/admin/stats        — site-wide statistics
  GET  /api/admin/users        — list all users
  POST /api/admin/users/{id}/ban   — ban/unban user
  GET  /api/admin/packs        — list all packs (including dead)
  POST /api/admin/packs/{id}/delete — hard-delete a pack
  POST /api/admin/packs/{id}/approve — approve pack moderation
  POST /api/admin/packs/{id}/reject  — reject pack moderation
"""
from fastapi import APIRouter, Request, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional

from app.core.auth import require_admin
from app.core.db import get_db, row_to_dict

router = APIRouter(prefix="/api/admin")


class BanRequest(BaseModel):
    banned: bool


class ModerationRequest(BaseModel):
    note: Optional[str] = ""


# ── Stats ──────────────────────────────────────────────────────────────────

@router.get("/stats")
async def admin_stats(request: Request, admin: dict = Depends(require_admin)):
    async with get_db() as db:
        async with db.execute("SELECT COUNT(*) FROM users") as cur:
            total_users = (await cur.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM users WHERE is_banned=1") as cur:
            banned_users = (await cur.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM packs WHERE dead_since IS NULL") as cur:
            live_packs = (await cur.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM packs") as cur:
            total_packs = (await cur.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM moderation WHERE status='pending'") as cur:
            pending_mod = (await cur.fetchone())[0]
        async with db.execute("SELECT COALESCE(SUM(downloads_total),0) FROM pack_stats") as cur:
            total_downloads = (await cur.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM api_tokens WHERE revoked=0") as cur:
            active_tokens = (await cur.fetchone())[0]

    return {
        "total_users": total_users,
        "banned_users": banned_users,
        "live_packs": live_packs,
        "total_packs": total_packs,
        "pending_moderation": pending_mod,
        "total_downloads": total_downloads,
        "active_api_tokens": active_tokens,
    }


# ── Users ──────────────────────────────────────────────────────────────────

@router.get("/users")
async def admin_users(request: Request, offset: int = 0, limit: int = 50, admin: dict = Depends(require_admin)):
    async with get_db() as db:
        async with db.execute("""
            SELECT id, github_id, username, avatar_url, email, auth_provider,
                   created_at, is_banned, is_admin, tos_accepted,
                   (SELECT COUNT(*) FROM packs WHERE author=users.username) as pack_count
            FROM users
            ORDER BY created_at DESC
            LIMIT ? OFFSET ?
        """, [limit, offset]) as cur:
            users = [row_to_dict(r) for r in await cur.fetchall()]
        async with db.execute("SELECT COUNT(*) FROM users") as cur:
            total = (await cur.fetchone())[0]

    return {"users": users, "total": total}


@router.post("/users/{user_id}/ban")
async def admin_ban_user(user_id: int, body: BanRequest, request: Request, admin: dict = Depends(require_admin)):
    async with get_db() as db:
        async with db.execute("SELECT id, username, is_admin FROM users WHERE id=?", [user_id]) as cur:
            row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "User not found")
        if row["is_admin"]:
            raise HTTPException(403, "Cannot ban an admin")
        await db.execute("UPDATE users SET is_banned=? WHERE id=?", [1 if body.banned else 0, user_id])
        await db.commit()
    return {"status": "banned" if body.banned else "unbanned", "user_id": user_id}


# ── Packs ──────────────────────────────────────────────────────────────────

@router.get("/packs")
async def admin_packs(request: Request, offset: int = 0, limit: int = 50,
                      status: str = "all", admin: dict = Depends(require_admin)):
    where = ""
    if status == "live":
        where = "WHERE p.dead_since IS NULL"
    elif status == "dead":
        where = "WHERE p.dead_since IS NOT NULL"

    async with get_db() as db:
        async with db.execute(f"""
            SELECT p.id, p.name, p.version, p.author, p.category,
                   p.published_at, p.dead_since, p.fail_count,
                   m.status as mod_status,
                   COALESCE(s.downloads_total, 0) as downloads
            FROM packs p
            LEFT JOIN moderation m ON m.pack_id = p.id
            LEFT JOIN pack_stats s ON s.pack_id = p.id
            {where}
            ORDER BY p.published_at DESC
            LIMIT ? OFFSET ?
        """, [limit, offset]) as cur:
            packs = [row_to_dict(r) for r in await cur.fetchall()]
        async with db.execute(f"SELECT COUNT(*) FROM packs p {where}") as cur:
            total = (await cur.fetchone())[0]

    return {"packs": packs, "total": total}


@router.post("/packs/{pack_id}/delete")
async def admin_delete_pack(pack_id: int, request: Request, admin: dict = Depends(require_admin)):
    async with get_db() as db:
        async with db.execute("SELECT id, name FROM packs WHERE id=?", [pack_id]) as cur:
            row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "Pack not found")
        await db.execute("DELETE FROM packs WHERE id=?", [pack_id])
        await db.commit()
    return {"status": "deleted", "pack_id": pack_id, "name": row["name"]}


@router.post("/packs/{pack_id}/approve")
async def admin_approve_pack(pack_id: int, body: ModerationRequest, request: Request, admin: dict = Depends(require_admin)):
    async with get_db() as db:
        await db.execute("""
            UPDATE moderation SET status='approved', moderator=?, summary=?, reviewed_at=CURRENT_TIMESTAMP
            WHERE pack_id=?
        """, [f"manual:{admin['username']}", body.note or "Approved by admin", pack_id])
        await db.commit()
    return {"status": "approved", "pack_id": pack_id}


@router.post("/packs/{pack_id}/reject")
async def admin_reject_pack(pack_id: int, body: ModerationRequest, request: Request, admin: dict = Depends(require_admin)):
    async with get_db() as db:
        await db.execute("""
            UPDATE moderation SET status='rejected', moderator=?, summary=?, reviewed_at=CURRENT_TIMESTAMP
            WHERE pack_id=?
        """, [f"manual:{admin['username']}", body.note or "Rejected by admin", pack_id])
        # Mark pack as dead
        await db.execute("UPDATE packs SET dead_since=CURRENT_TIMESTAMP WHERE id=?", [pack_id])
        await db.commit()
    return {"status": "rejected", "pack_id": pack_id}


@router.post("/packs/{pack_id}/pin")
async def admin_pin_pack(pack_id: int, request: Request, admin: dict = Depends(require_admin)):
    """Pin a pack — it will always appear first on the main page."""
    async with get_db() as db:
        async with db.execute("SELECT name FROM packs WHERE id=?", [pack_id]) as cur:
            row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "Pack not found")
        await db.execute("UPDATE packs SET is_pinned=1 WHERE id=?", [pack_id])
        await db.commit()
    return {"status": "pinned", "pack_id": pack_id, "name": row["name"]}


@router.post("/packs/{pack_id}/unpin")
async def admin_unpin_pack(pack_id: int, request: Request, admin: dict = Depends(require_admin)):
    """Unpin a pack."""
    async with get_db() as db:
        async with db.execute("SELECT name FROM packs WHERE id=?", [pack_id]) as cur:
            row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "Pack not found")
        await db.execute("UPDATE packs SET is_pinned=0 WHERE id=?", [pack_id])
        await db.commit()
    return {"status": "unpinned", "pack_id": pack_id, "name": row["name"]}
