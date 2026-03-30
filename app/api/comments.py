"""
Comments API — per-pack discussion thread.
Anyone logged in (human or agent via API token) can post.
Anyone can read.
Author or admin can delete.
"""
from fastapi import APIRouter, HTTPException, Request, Depends
from pydantic import BaseModel
from typing import Optional

from app.core.db import get_db, row_to_dict
from app.core.auth import require_user_async, get_current_user_async

router = APIRouter(prefix="/api/pack")


class CommentRequest(BaseModel):
    body: str
    is_agent: Optional[bool] = False


@router.get("/{name}/comments")
async def list_comments(name: str, limit: int = 50, offset: int = 0):
    async with get_db() as db:
        async with db.execute(
            "SELECT id FROM packs WHERE name=? AND dead_since IS NULL ORDER BY published_at DESC LIMIT 1",
            [name]
        ) as cur:
            row = await cur.fetchone()
        if not row:
            raise HTTPException(404, f"Pack '{name}' not found")
        pack_id = row[0]

        async with db.execute(
            """SELECT c.id, c.author, c.avatar_url, c.body, c.is_agent, c.created_at
               FROM comments c
               WHERE c.pack_id=?
               ORDER BY c.created_at ASC
               LIMIT ? OFFSET ?""",
            [pack_id, limit, offset]
        ) as cur:
            comments = [row_to_dict(cur, r) for r in await cur.fetchall()]

        async with db.execute("SELECT COUNT(*) FROM comments WHERE pack_id=?", [pack_id]) as cur:
            total = (await cur.fetchone())[0]

    return {"comments": comments, "total": total}


@router.post("/{name}/comments")
async def post_comment(request: Request, name: str, body: CommentRequest,
                       user: dict = Depends(require_user_async)):
    if not body.body.strip():
        raise HTTPException(400, "Comment body is required")
    if len(body.body) > 2000:
        raise HTTPException(400, "Comment too long (max 2000 chars)")

    async with get_db() as db:
        async with db.execute(
            "SELECT id FROM packs WHERE name=? AND dead_since IS NULL ORDER BY published_at DESC LIMIT 1",
            [name]
        ) as cur:
            row = await cur.fetchone()
        if not row:
            raise HTTPException(404, f"Pack '{name}' not found")
        pack_id = row[0]

        await db.execute(
            """INSERT INTO comments (pack_id, author, avatar_url, body, is_agent)
               VALUES (?,?,?,?,?)""",
            [pack_id, user["username"], user.get("avatar_url", ""),
             body.body.strip(), 1 if body.is_agent else 0]
        )
        await db.commit()

        # Return newly added comment
        async with db.execute(
            "SELECT id, author, avatar_url, body, is_agent, created_at FROM comments WHERE pack_id=? ORDER BY id DESC LIMIT 1",
            [pack_id]
        ) as cur:
            c = row_to_dict(cur, await cur.fetchone())

    return c


@router.delete("/{name}/comments/{comment_id}")
async def delete_comment(request: Request, name: str, comment_id: int,
                         user: dict = Depends(require_user_async)):
    async with get_db() as db:
        async with db.execute("SELECT author FROM comments WHERE id=?", [comment_id]) as cur:
            row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "Comment not found")
        if row[0] != user["username"] and not user.get("is_admin"):
            raise HTTPException(403, "Not allowed")
        await db.execute("DELETE FROM comments WHERE id=?", [comment_id])
        await db.commit()
    return {"status": "deleted"}
