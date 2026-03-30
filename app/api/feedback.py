"""
Feedback API — anyone (logged in or anonymous) can send feedback to admin.
Admin can list, view, mark as resolved, delete.
"""
import time
from collections import defaultdict
from fastapi import APIRouter, HTTPException, Request, Depends
from pydantic import BaseModel
from typing import Optional

from app.core.db import get_db, row_to_dict
from app.core.auth import require_admin, get_current_user

router = APIRouter(prefix="/api/feedback")

# Simple in-memory rate limit: max 3 messages per IP per hour
_feedback_rate: dict = defaultdict(list)
_RATE_LIMIT = 3
_RATE_WINDOW = 3600


def _check_rate_limit(ip: str):
    now = time.time()
    _feedback_rate[ip] = [t for t in _feedback_rate[ip] if now - t < _RATE_WINDOW]
    if len(_feedback_rate[ip]) >= _RATE_LIMIT:
        raise HTTPException(429, "Too many feedback messages. Please wait before sending again.")
    _feedback_rate[ip].append(now)


class FeedbackRequest(BaseModel):
    subject: str
    body: str
    email: Optional[str] = ""
    pack_name: Optional[str] = ""


@router.post("")
async def submit_feedback(request: Request, body: FeedbackRequest):
    ip = request.client.host if request.client else "unknown"
    _check_rate_limit(ip)
    if not body.subject.strip() or not body.body.strip():
        raise HTTPException(400, "Subject and body are required")
    if len(body.body) > 4000:
        raise HTTPException(400, "Message too long (max 4000 chars)")

    user = get_current_user(request)
    author = user.get("username", "anonymous") if user else "anonymous"

    async with get_db() as db:
        await db.execute(
            """INSERT INTO feedback (author, email, subject, body, pack_name)
               VALUES (?,?,?,?,?)""",
            [author, body.email or "", body.subject.strip(), body.body.strip(), body.pack_name or ""]
        )
        await db.commit()

    return {"status": "sent"}


@router.get("")
async def list_feedback(request: Request, status: str = "all", limit: int = 50, offset: int = 0,
                        _admin=Depends(require_admin)):
    condition = "" if status == "all" else "WHERE status = ?"
    params = [] if status == "all" else [status]

    async with get_db() as db:
        async with db.execute(
            f"SELECT COUNT(*) FROM feedback {condition}", params
        ) as cur:
            total = (await cur.fetchone())[0]

        async with db.execute(
            f"SELECT * FROM feedback {condition} ORDER BY created_at DESC LIMIT ? OFFSET ?",
            params + [limit, offset]
        ) as cur:
            rows = [row_to_dict(cur, r) for r in await cur.fetchall()]

    return {"items": rows, "total": total}


@router.post("/{fid}/resolve")
async def resolve_feedback(fid: int, _admin=Depends(require_admin)):
    async with get_db() as db:
        await db.execute("UPDATE feedback SET status='resolved' WHERE id=?", [fid])
        await db.commit()
    return {"status": "resolved"}


@router.delete("/{fid}")
async def delete_feedback(fid: int, _admin=Depends(require_admin)):
    async with get_db() as db:
        await db.execute("DELETE FROM feedback WHERE id=?", [fid])
        await db.commit()
    return {"status": "deleted"}
