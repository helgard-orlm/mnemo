"""
Pack CRUD — search, publish, resolve, detail, rate.
"""
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Request, Depends, BackgroundTasks
from pydantic import BaseModel

from app.core.db import get_db, row_to_dict
from app.core.manifest import fetch_json, validate_manifest, verify_download, ManifestError
from app.core.auth import require_user, require_user_async, get_current_user

from app.core.config import cfg
from collections import defaultdict

router = APIRouter(prefix="/api")

# ── Publish rate limit (in-memory, per user) ─────────────────────────────────
_publish_timestamps: dict = defaultdict(list)

def _check_publish_rate(username: str) -> None:
    """Allow at most cfg.RATE_LIMIT_PUBLISH publishes per hour per user."""
    limit = cfg.RATE_LIMIT_PUBLISH
    window = 3600
    now = time.time()
    ts = _publish_timestamps[username]
    _publish_timestamps[username] = [t for t in ts if now - t < window]
    if len(_publish_timestamps[username]) >= limit:
        raise HTTPException(429, f"Publish rate limit exceeded: max {limit} per hour")
    _publish_timestamps[username].append(now)


# ── Search ────────────────────────────────────────────────────────────────────

@router.get("/search")
async def search(
    q: str = "", tags: str = "", page: int = 1, limit: int = 20,
    category: str = "", agent: str = "", model: str = "", os: str = ""
):
    limit = min(limit, 100)
    offset = (page - 1) * limit

    async with get_db() as db:
        conditions = ["p.dead_since IS NULL"]
        params = []

        if q:
            conditions.append("(p.name LIKE ? OR p.description LIKE ? OR p.tags LIKE ?)")
            like = f"%{q}%"
            params += [like, like, like]

        if tags:
            for tag in tags.split(","):
                tag = tag.strip()
                if tag:
                    conditions.append("p.tags LIKE ?")
                    params.append(f'%"{tag}"%')

        if category:
            conditions.append("p.category = ?")
            params.append(category)

        if agent:
            # match any of the comma-separated agents
            agent_conds = []
            for a in agent.split(","):
                a = a.strip()
                if a:
                    agent_conds.append("(p.agent_compat LIKE ? OR p.agent_compat LIKE ?)")
                    params += [f'%"{a}"%', '%"any"%']
            if agent_conds:
                conditions.append(f"({' OR '.join(agent_conds)})")

        if model:
            model_conds = []
            for m_ in model.split(","):
                m_ = m_.strip()
                if m_:
                    model_conds.append("(p.model_compat LIKE ? OR p.model_compat LIKE ?)")
                    params += [f'%"{m_}"%', '%"any"%']
            if model_conds:
                conditions.append(f"({' OR '.join(model_conds)})")

        if os:
            os_conds = []
            for o in os.split(","):
                o = o.strip()
                if o:
                    os_conds.append("(p.os_compat LIKE ? OR p.os_compat LIKE ?)")
                    params += [f'%"{o}"%', '%"any"%']
            if os_conds:
                conditions.append(f"({' OR '.join(os_conds)})")

        where = " AND ".join(conditions)
        sql = f"""
            SELECT p.*, s.downloads_total, s.rating_avg, s.rating_count
            FROM packs p
            LEFT JOIN pack_stats s ON s.pack_id = p.id
            WHERE {where}
            ORDER BY p.is_pinned DESC, s.downloads_total DESC, p.published_at DESC
            LIMIT ? OFFSET ?
        """
        params += [limit, offset]
        async with db.execute(sql, params) as cur:
            rows = await cur.fetchall()

        # Count total
        async with db.execute(f"SELECT COUNT(*) FROM packs p WHERE {where}", params[:-2]) as cur:
            total = (await cur.fetchone())[0]

    return {
        "results": [row_to_dict(r) for r in rows],
        "total": total,
        "page": page,
        "pages": (total + limit - 1) // limit
    }


# ── Pack detail ───────────────────────────────────────────────────────────────

@router.get("/pack/{name}")
async def pack_latest(name: str):
    async with get_db() as db:
        async with db.execute("""
            SELECT p.*, s.downloads_total, s.rating_avg, s.rating_count
            FROM packs p LEFT JOIN pack_stats s ON s.pack_id = p.id
            WHERE p.name = ? AND p.dead_since IS NULL
            ORDER BY p.published_at DESC LIMIT 1
        """, [name]) as cur:
            row = await cur.fetchone()
    if not row:
        raise HTTPException(404, f"Pack '{name}' not found")
    return row_to_dict(row)


@router.get("/pack/{name}/{version}")
async def pack_version(name: str, version: str):
    async with get_db() as db:
        async with db.execute("""
            SELECT p.*, s.downloads_total, s.rating_avg, s.rating_count
            FROM packs p LEFT JOIN pack_stats s ON s.pack_id = p.id
            WHERE p.name = ? AND p.version = ?
        """, [name, version]) as cur:
            row = await cur.fetchone()
    if not row:
        raise HTTPException(404, f"Pack '{name}@{version}' not found")
    return row_to_dict(row)


@router.get("/pack/{name}/versions")
async def pack_versions(name: str):
    async with get_db() as db:
        async with db.execute("""
            SELECT version, published_at, dead_since FROM packs
            WHERE name = ? ORDER BY published_at DESC
        """, [name]) as cur:
            rows = await cur.fetchall()
    return [dict(r) for r in rows]


# ── Resolve magnet ────────────────────────────────────────────────────────────

@router.get("/resolve/{name}")
async def resolve(name: str, version: Optional[str] = None):
    """Resolve pack name (+ optional version) to download URLs."""
    async with get_db() as db:
        if version:
            async with db.execute(
                "SELECT id, name, version, download_url, hash_sha256 FROM packs WHERE name=? AND version=?",
                [name, version]
            ) as cur:
                row = await cur.fetchone()
        else:
            async with db.execute(
                "SELECT id, name, version, download_url, hash_sha256 FROM packs WHERE name=? AND dead_since IS NULL ORDER BY published_at DESC LIMIT 1",
                [name]
            ) as cur:
                row = await cur.fetchone()

        if not row:
            raise HTTPException(404, f"Pack not found")

        pack = dict(row)
        # Get all alive mirrors
        async with db.execute(
            "SELECT url FROM mirrors WHERE pack_id=? AND alive=1", [pack["id"]]
        ) as cur:
            mirrors = [r[0] for r in await cur.fetchall()]

    # Primary URL first, then mirrors
    urls = list(dict.fromkeys([pack["download_url"]] + mirrors))

    return {
        "name": pack["name"],
        "version": pack["version"],
        "hash_sha256": pack["hash_sha256"],
        "urls": urls,
        "magnet": f"mnemo://{pack['name']}@sha256:{pack['hash_sha256']}?v={pack['version']}&tracker={cfg.BASE_URL}"
    }


# ── Publish ───────────────────────────────────────────────────────────────────

class PublishRequest(BaseModel):
    manifest_url: str
    mirror_urls: list[str] = []


@router.post("/publish")
async def publish(request: Request, body: PublishRequest, background_tasks: BackgroundTasks, user: dict = Depends(require_user_async)):
    _check_publish_rate(user["username"])
    # 1. Fetch manifest
    try:
        raw_manifest = fetch_json(body.manifest_url)
        manifest = validate_manifest(raw_manifest)
    except ManifestError as e:
        raise HTTPException(400, str(e))

    name = manifest["name"]
    version = manifest["version"]

    # 2. Check duplicate
    async with get_db() as db:
        async with db.execute("SELECT id FROM packs WHERE name=? AND version=?", [name, version]) as cur:
            if await cur.fetchone():
                raise HTTPException(409, f"Pack {name}@{version} already exists")

    # 3. Verify download + hash (always — no skip allowed)
    try:
        verify_download(manifest["download_url"], manifest["hash_sha256"])
    except ManifestError as e:
        raise HTTPException(400, f"Pack verification failed: {e}")

    # 5. Insert into DB
    async with get_db() as db:
        async with db.execute("""
            INSERT INTO packs (name, version, description, author, manifest_url,
                download_url, hash_sha256, tags, agent_compat, model_compat,
                os_compat, category, depends, entry, license, published_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)
        """, [
            name, version, manifest["description"],
            user["username"],
            body.manifest_url,
            manifest["download_url"],
            manifest["hash_sha256"],
            json.dumps(manifest.get("tags", [])),
            json.dumps(manifest.get("agent_compat", [])),
            json.dumps(manifest.get("model_compat", [])),
            json.dumps(manifest.get("os_compat", ["any"])),
            manifest.get("category", "other"),
            json.dumps(manifest.get("depends", [])),
            manifest.get("entry", "skills/main.md"),
            manifest.get("license", "MIT"),
        ]) as cur:
            pack_id = cur.lastrowid

        # Insert pack_stats row
        await db.execute("INSERT INTO pack_stats (pack_id) VALUES (?)", [pack_id])

        # Insert extra mirrors
        for url in body.mirror_urls:
            await db.execute("INSERT OR IGNORE INTO mirrors (pack_id, url) VALUES (?,?)", [pack_id, url])

        # Create moderation row — status pending
        await db.execute(
            "INSERT INTO moderation (pack_id, status) VALUES (?, 'pending')",
            [pack_id]
        )

        # Hide pack from search until approved
        await db.execute("UPDATE packs SET dead_since='PENDING' WHERE id=?", [pack_id])

        await db.commit()

    # 6. Create BitTorrent seed (best-effort — don't fail publish if BT unavailable)
    bt_magnet = None
    try:
        from app.core.torrent import create_torrent, add_to_transmission
        from datetime import datetime, timedelta
        import urllib.request as _ur

        # Download pack file to local storage
        packs_dir = Path("/app/data/static/packs")
        packs_dir.mkdir(parents=True, exist_ok=True)
        pack_filename = f"{name}-{version}.tar.gz"
        pack_path = packs_dir / pack_filename

        with _ur.urlopen(manifest["download_url"], timeout=60) as resp:
            pack_path.write_bytes(resp.read())

        # Create .torrent and start seeding
        torrent_path, bt_magnet = create_torrent(pack_path)
        add_to_transmission(torrent_path, pack_path)
        expires_at = (datetime.utcnow() + timedelta(hours=24)).isoformat()

        async with get_db() as db:
            await db.execute(
                "UPDATE packs SET bt_magnet=?, torrent_expires_at=? WHERE id=?",
                [bt_magnet, expires_at, pack_id]
            )
            await db.commit()
    except Exception as e:
        import traceback
        print(f"[publish] BT seed error (non-fatal): {e}\n{traceback.format_exc()}")

    # Notify moderator via Telegram
    from app.core.moderation import notify_new_submission
    notify_new_submission(name, version, user["username"], pack_id)

    # Auto-scan in background
    if cfg.SCAN_ENABLED:
        from app.core.scanner import scan_pack
        background_tasks.add_task(scan_pack,
            pack_id=pack_id, pack_name=name, pack_version=version,
            download_url=manifest["download_url"], hash_sha256=manifest["hash_sha256"],
            description=manifest.get("description", ""),
            author=user["username"],
            category=manifest.get("category", "other"),
            tags=json.dumps(manifest.get("tags", [])),
            entry=manifest.get("entry", "skills/main.md"),
        )

    return {
        "ok": True,
        "pack_id": pack_id,
        "name": name,
        "version": version,
        "status": "pending_review",
        "message": "Pack submitted for moderation review. It will be visible after approval.",
        "magnet": f"mnemo://{name}@sha256:{manifest['hash_sha256']}?v={version}&tracker={cfg.BASE_URL}",
        "bt_magnet": bt_magnet,
    }


# ── Manual Publish ────────────────────────────────────────────────────────────

class ManualPublishRequest(BaseModel):
    name: str
    version: str
    description: str
    download_url: str
    hash_sha256: str
    tags: list[str] = []
    category: str = "other"
    agent_compat: list[str] = []
    model_compat: list[str] = []
    os_compat: list[str] = ["any"]
    license: str = "MIT"
    readme: str = ""


@router.post("/publish/manual")
async def publish_manual(request: Request, body: ManualPublishRequest, background_tasks: BackgroundTasks, user: dict = Depends(require_user_async)):
    _check_publish_rate(user["username"])
    from app.core.manifest import validate_manifest, verify_download, ManifestError, NAME_RE, SEMVER_RE

    # Basic validation
    if not NAME_RE.match(body.name):
        raise HTTPException(400, "Invalid name: use lowercase letters, numbers, hyphens (3-64 chars)")
    if not SEMVER_RE.match(body.version):
        raise HTTPException(400, "Invalid version: use semver (e.g. 1.0.0)")
    if not body.description.strip():
        raise HTTPException(400, "Description is required")
    if not body.download_url.startswith("http"):
        raise HTTPException(400, "download_url must be a valid URL")
    if not body.hash_sha256 or len(body.hash_sha256) != 64:
        raise HTTPException(400, "hash_sha256 must be a 64-char hex string")

    # Build manifest dict and validate through normal pipeline
    raw = {
        "name": body.name,
        "version": body.version,
        "description": body.description,
        "author": user["username"],
        "download_url": body.download_url,
        "hash_sha256": body.hash_sha256,
        "tags": body.tags,
        "category": body.category,
        "agent_compat": body.agent_compat,
        "model_compat": body.model_compat,
        "os_compat": body.os_compat,
        "license": body.license,
        "entry": "skills/main.md",
    }
    try:
        manifest = validate_manifest(raw)
    except ManifestError as e:
        raise HTTPException(400, str(e))

    name = manifest["name"]
    version = manifest["version"]

    # Check duplicate
    async with get_db() as db:
        async with db.execute("SELECT id FROM packs WHERE name=? AND version=?", [name, version]) as cur:
            if await cur.fetchone():
                raise HTTPException(409, f"Pack {name}@{version} already exists")

    # Verify hash
    try:
        verify_download(manifest["download_url"], manifest["hash_sha256"])
    except ManifestError as e:
        raise HTTPException(400, f"Pack verification failed: {e}")

    # Insert
    async with get_db() as db:
        async with db.execute("""
            INSERT INTO packs (name, version, description, author, manifest_url,
                download_url, hash_sha256, tags, agent_compat, model_compat,
                os_compat, category, depends, entry, license, readme, published_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)
        """, [
            name, version, manifest["description"],
            user["username"],
            "",  # no manifest_url for manual
            manifest["download_url"],
            manifest["hash_sha256"],
            json.dumps(manifest.get("tags", [])),
            json.dumps(manifest.get("agent_compat", [])),
            json.dumps(manifest.get("model_compat", [])),
            json.dumps(manifest.get("os_compat", ["any"])),
            manifest.get("category", "other"),
            json.dumps([]),
            manifest.get("entry", "skills/main.md"),
            manifest.get("license", "MIT"),
            body.readme.strip(),
        ]) as cur:
            pack_id = cur.lastrowid

        await db.execute("INSERT INTO pack_stats (pack_id) VALUES (?)", [pack_id])
        await db.execute("INSERT INTO moderation (pack_id, status) VALUES (?, 'pending')", [pack_id])
        await db.execute("UPDATE packs SET dead_since='PENDING' WHERE id=?", [pack_id])
    await db.commit()

    from app.core.moderation import notify_new_submission
    notify_new_submission(name, version, user["username"], pack_id)

    # Create BitTorrent seed (best-effort — same as /publish flow)
    bt_magnet = None
    try:
        from app.core.torrent import create_torrent, add_to_transmission
        from datetime import datetime, timedelta
        import urllib.request as _ur

        packs_dir = Path("/app/data/static/packs")
        packs_dir.mkdir(parents=True, exist_ok=True)
        pack_filename = f"{name}-{version}.tar.gz"
        pack_path = packs_dir / pack_filename

        with _ur.urlopen(manifest["download_url"], timeout=60) as resp:
            pack_path.write_bytes(resp.read())

        torrent_path, bt_magnet = create_torrent(pack_path)
        add_to_transmission(torrent_path, pack_path)
        expires_at = (datetime.utcnow() + timedelta(hours=24)).isoformat()

        async with get_db() as db:
            await db.execute(
                "UPDATE packs SET bt_magnet=?, torrent_expires_at=? WHERE id=?",
                [bt_magnet, expires_at, pack_id]
            )
            await db.commit()
    except Exception as e:
        import traceback
        print(f"[publish_manual] BT seed error (non-fatal): {e}\n{traceback.format_exc()}")

    # Auto-scan in background
    if cfg.SCAN_ENABLED:
        from app.core.scanner import scan_pack
        background_tasks.add_task(scan_pack,
            pack_id=pack_id, pack_name=name, pack_version=version,
            download_url=manifest["download_url"], hash_sha256=manifest["hash_sha256"],
            description=manifest.get("description", ""),
            author=user["username"],
            category=manifest.get("category", "other"),
            tags=json.dumps(manifest.get("tags", [])),
            entry=manifest.get("entry", "skills/main.md"),
        )

    return {
        "ok": True,
        "pack_id": pack_id,
        "name": name,
        "version": version,
        "status": "pending_review",
        "message": "Pack submitted for moderation. It will be visible after approval.",
        "bt_magnet": bt_magnet,
        "magnet": f"mnemo://{name}@sha256:{manifest['hash_sha256']}?v={version}&tracker={cfg.BASE_URL}",
    }


# ── Rate ──────────────────────────────────────────────────────────────────────

class RateRequest(BaseModel):
    score: int
    comment: str = ""


@router.post("/pack/{name}/rate")
async def rate_pack(request: Request, name: str, body: RateRequest, user: dict = Depends(require_user_async)):
    if not 1 <= body.score <= 5:
        raise HTTPException(400, "Score must be between 1 and 5")

    async with get_db() as db:
        async with db.execute("SELECT id FROM packs WHERE name=? AND dead_since IS NULL ORDER BY published_at DESC LIMIT 1", [name]) as cur:
            row = await cur.fetchone()
        if not row:
            raise HTTPException(404, f"Pack '{name}' not found")
        pack_id = row[0]

        await db.execute("""
            INSERT INTO ratings (pack_id, author, score, comment)
            VALUES (?,?,?,?)
            ON CONFLICT(pack_id, author) DO UPDATE SET score=excluded.score, comment=excluded.comment
        """, [pack_id, user["username"], body.score, body.comment])

        # Recalculate avg
        async with db.execute("SELECT AVG(score), COUNT(*) FROM ratings WHERE pack_id=?", [pack_id]) as cur:
            avg, count = await cur.fetchone()

        await db.execute("""
            UPDATE pack_stats SET rating_avg=?, rating_count=?, last_updated=CURRENT_TIMESTAMP
            WHERE pack_id=?
        """, [round(avg, 2), count, pack_id])
        await db.commit()

    return {"ok": True, "rating_avg": round(avg, 2), "rating_count": count}


# ── Stats ─────────────────────────────────────────────────────────────────────

@router.get("/stats")
async def stats():
    async with get_db() as db:
        async with db.execute("SELECT COUNT(*) FROM packs WHERE dead_since IS NULL") as cur:
            live_packs = (await cur.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM packs WHERE dead_since IS NOT NULL") as cur:
            dead_packs = (await cur.fetchone())[0]
        async with db.execute("SELECT COUNT(DISTINCT author) FROM packs") as cur:
            authors = (await cur.fetchone())[0]
        async with db.execute("SELECT SUM(downloads_total) FROM pack_stats") as cur:
            downloads = (await cur.fetchone())[0] or 0

    return {
        "live_packs": live_packs,
        "dead_packs": dead_packs,
        "authors": authors,
        "total_downloads": downloads,
    }
