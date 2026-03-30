"""
Moderation API — used by the local Hermes moderator agent.
Protected by MODERATION_API_KEY (simple bearer token, set in .env).
"""
import json
from datetime import datetime
from fastapi import APIRouter, HTTPException, Header
from pydantic import BaseModel
from typing import Optional

from app.core.db import get_db, row_to_dict
from app.core.config import cfg
from app.core.moderation import ModerationStatus, notify_moderation_result

router = APIRouter(prefix="/api/moderation")


def require_mod_key(x_moderation_key: str = Header(default="")):
    if not cfg.MODERATION_API_KEY:
        raise HTTPException(500, "MODERATION_API_KEY not configured on server")
    if x_moderation_key != cfg.MODERATION_API_KEY:
        raise HTTPException(403, "Invalid moderation key")


# ── List pending packs ────────────────────────────────────────────────────────

@router.get("/pending")
async def list_pending(x_moderation_key: str = Header(default="")):
    require_mod_key(x_moderation_key)
    async with get_db() as db:
        async with db.execute("""
            SELECT p.id, p.name, p.version, p.description, p.author,
                   p.download_url, p.manifest_url, p.hash_sha256,
                   p.tags, p.entry, m.created_at
            FROM packs p
            JOIN moderation m ON m.pack_id = p.id
            WHERE m.status = 'pending'
            ORDER BY m.created_at ASC
        """) as cur:
            rows = await cur.fetchall()
    return {"pending": [row_to_dict(r) for r in rows], "count": len(rows)}


# ── Submit review result ──────────────────────────────────────────────────────

class ReviewResult(BaseModel):
    pack_id: int
    status: str           # approved | rejected
    summary: str          # human-readable overall summary
    checks: dict          # {check_name: {"pass": bool, "note": str}}
    moderator: str        # model name used


@router.post("/review")
async def submit_review(body: ReviewResult,
                        x_moderation_key: str = Header(default="")):
    require_mod_key(x_moderation_key)

    if body.status not in (ModerationStatus.APPROVED, ModerationStatus.REJECTED):
        raise HTTPException(400, "status must be 'approved' or 'rejected'")

    async with get_db() as db:
        # Verify pack exists
        async with db.execute(
            "SELECT name, version, author FROM packs WHERE id=?", [body.pack_id]
        ) as cur:
            pack = await cur.fetchone()
        if not pack:
            raise HTTPException(404, f"Pack id={body.pack_id} not found")

        name, version, author = pack["name"], pack["version"], pack["author"]

        # Update moderation row
        await db.execute("""
            UPDATE moderation
            SET status=?, checks=?, summary=?, moderator=?, reviewed_at=?
            WHERE pack_id=?
        """, [
            body.status,
            json.dumps(body.checks),
            body.summary,
            body.moderator,
            datetime.utcnow().isoformat(),
            body.pack_id
        ])

        # If approved → make visible (clear dead_since)
        # If rejected → keep hidden (dead_since='REJECTED')
        if body.status == ModerationStatus.APPROVED:
            await db.execute(
                "UPDATE packs SET dead_since=NULL WHERE id=?", [body.pack_id]
            )
        else:
            await db.execute(
                "UPDATE packs SET dead_since='REJECTED' WHERE id=?", [body.pack_id]
            )

        await db.commit()

    # Notify via Telegram
    notify_moderation_result(name, version, body.status, body.summary)

    return {
        "ok": True,
        "pack_id": body.pack_id,
        "name": name,
        "version": version,
        "status": body.status
    }


# ── Pack detail for moderator ─────────────────────────────────────────────────

@router.get("/pack/{pack_id}")
async def mod_pack_detail(pack_id: int,
                          x_moderation_key: str = Header(default="")):
    require_mod_key(x_moderation_key)
    async with get_db() as db:
        async with db.execute("""
            SELECT p.*, m.status as mod_status, m.checks, m.summary, m.moderator
            FROM packs p
            LEFT JOIN moderation m ON m.pack_id = p.id
            WHERE p.id=?
        """, [pack_id]) as cur:
            row = await cur.fetchone()
    if not row:
        raise HTTPException(404, "Pack not found")
    return row_to_dict(row)
