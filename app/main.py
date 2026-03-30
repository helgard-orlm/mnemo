"""
Mnemo — AI Agent Skill Pack Tracker
FastAPI application entrypoint.
"""
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import HTMLResponse
from pathlib import Path

from app.core.config import cfg
from app.core.db import init_db
from app.core.auth import init_auth
from app.api.packs import router as packs_router
from app.api.auth import router as auth_router
from app.api.bootstrap import router as bootstrap_router
from app.api.pow import router as pow_router
from app.api.email_auth import router as email_auth_router
from app.api.moderation import router as moderation_router
from app.api.tokens import router as tokens_router
from app.api.admin import router as admin_router
from app.api.profile import router as profile_router
from app.api.feedback import router as feedback_router
from app.api.comments import router as comments_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    import secrets, logging
    secret_key = cfg.SECRET_KEY
    if not secret_key:
        secret_key = secrets.token_hex(32)
        logging.warning(
            "SECRET_KEY is not set — using a random key. "
            "All sessions will be invalidated on restart. "
            "Set SECRET_KEY in your .env for production."
        )
    await init_db()
    init_auth(
        github_client_id=cfg.GITHUB_CLIENT_ID,
        github_client_secret=cfg.GITHUB_CLIENT_SECRET,
        secret_key=secret_key,
        base_url=cfg.BASE_URL,
    )
    from app.core.pow import init_pow
    from app.core.email_auth import init_email_auth
    init_pow(secret_key)
    init_email_auth(secret_key)
    yield


import os as _os
_DEBUG = _os.getenv("DEBUG", "false").lower() == "true"

app = FastAPI(
    title="Mnemo",
    description="AI Agent Skill Pack Tracker",
    version="0.1.0",
    lifespan=lifespan,
    # Swagger/ReDoc only in DEBUG mode — disable in production to avoid API enumeration
    docs_url="/api/docs" if _DEBUG else None,
    redoc_url="/api/redoc" if _DEBUG else None,
    openapi_url="/api/openapi.json" if _DEBUG else None,
)

BASE_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

# Serve uploaded pack files from data/static/packs
_packs_dir = Path("/app/data/static/packs")
_packs_dir.mkdir(parents=True, exist_ok=True)
app.mount("/files", StaticFiles(directory=str(_packs_dir)), name="files")

# API routers
app.include_router(comments_router)  # must be before packs_router to avoid /{name} catch-all
app.include_router(packs_router)
app.include_router(auth_router)
app.include_router(bootstrap_router)
app.include_router(pow_router)
app.include_router(email_auth_router)
app.include_router(moderation_router)
app.include_router(tokens_router)
app.include_router(admin_router)
app.include_router(profile_router)
app.include_router(feedback_router)


# ── HTML Pages ────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    from app.core.db import get_db, row_to_dict
    from app.core.auth import get_current_user

    async with get_db() as db:
        async with db.execute("""
            SELECT p.*, s.downloads_total, s.rating_avg, s.rating_count
            FROM packs p LEFT JOIN pack_stats s ON s.pack_id = p.id
            WHERE p.dead_since IS NULL
            ORDER BY s.downloads_total DESC, p.published_at DESC
            LIMIT 20
        """) as cur:
            top_packs = [row_to_dict(r) for r in await cur.fetchall()]

        async with db.execute("SELECT COUNT(*) FROM packs WHERE dead_since IS NULL") as cur:
            total_packs = (await cur.fetchone())[0]
        async with db.execute("SELECT COUNT(DISTINCT author) FROM packs") as cur:
            total_authors = (await cur.fetchone())[0]
        async with db.execute("SELECT SUM(downloads_total) FROM pack_stats") as cur:
            total_downloads = (await cur.fetchone())[0] or 0

    user = get_current_user(request)
    return templates.TemplateResponse("index.html", {
        "request": request,
        "packs": top_packs,
        "total_packs": total_packs,
        "total_authors": total_authors,
        "total_downloads": total_downloads,
        "user": user,
        "base_url": cfg.BASE_URL,
    })


@app.get("/pack/{name}", response_class=HTMLResponse)
async def pack_page(request: Request, name: str):
    from app.core.db import get_db, row_to_dict
    from app.core.auth import get_current_user

    async with get_db() as db:
        async with db.execute("""
            SELECT p.*, s.downloads_total, s.rating_avg, s.rating_count
            FROM packs p LEFT JOIN pack_stats s ON s.pack_id = p.id
            WHERE p.name=? AND p.dead_since IS NULL
            ORDER BY p.published_at DESC LIMIT 1
        """, [name]) as cur:
            pack = row_to_dict(await cur.fetchone())

        if not pack:
            return templates.TemplateResponse("404.html", {"request": request}, status_code=404)

        async with db.execute("""
            SELECT r.score, r.comment, r.author, r.created_at
            FROM ratings r WHERE r.pack_id=?
            ORDER BY r.created_at DESC LIMIT 20
        """, [pack["id"]]) as cur:
            ratings = [dict(r) for r in await cur.fetchall()]

        async with db.execute("""
            SELECT url, alive FROM mirrors WHERE pack_id=?
        """, [pack["id"]]) as cur:
            mirrors = [dict(r) for r in await cur.fetchall()]

    user = get_current_user(request)
    magnet = f"mnemo://{name}@sha256:{pack['hash_sha256']}?v={pack['version']}&tracker={cfg.BASE_URL}"

    return templates.TemplateResponse("pack.html", {
        "request": request,
        "pack": pack,
        "ratings": ratings,
        "mirrors": mirrors,
        "magnet": magnet,
        "user": user,
    })


@app.get("/search", response_class=HTMLResponse)
async def search_page(request: Request, q: str = "", tags: str = ""):
    from app.core.auth import get_current_user
    user = get_current_user(request)
    return templates.TemplateResponse("search.html", {
        "request": request,
        "q": q,
        "tags": tags,
        "user": user,
    })


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    from app.core.auth import get_current_user
    user = get_current_user(request)
    if user:
        return HTMLResponse(status_code=302, headers={"Location": "/"})
    return templates.TemplateResponse("login.html", {"request": request, "user": None})


@app.get("/terms", response_class=HTMLResponse)
async def terms_page(request: Request, accept: str = ""):
    from app.core.auth import get_current_user
    user = get_current_user(request)
    next_url = request.query_params.get("next", "/publish")
    # show_accept = always show accept form (logged in or not)
    tos_already_accepted = False
    if user:
        from app.core.db import get_db
        async with get_db() as db:
            async with db.execute(
                "SELECT tos_accepted FROM users WHERE github_id=?", [user["github_id"]]
            ) as cur:
                row = await cur.fetchone()
            tos_already_accepted = bool(row and row[0])
    show_accept = not tos_already_accepted
    return templates.TemplateResponse("terms.html", {
        "request": request,
        "user": user,
        "show_accept": show_accept,
        "next_url": next_url,
        "tos_date": "March 30, 2026",
    })


@app.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request):
    from app.core.auth import get_current_user_async
    user = await get_current_user_async(request)
    if not user:
        return HTMLResponse(status_code=302, headers={"Location": "/auth/login?next=/settings"})
    return templates.TemplateResponse("settings.html", {
        "request": request,
        "user": user,
        "base_url": cfg.BASE_URL,
    })


@app.get("/admin", response_class=HTMLResponse)
async def admin_page(request: Request):
    from app.core.auth import get_current_user_async
    from app.core.config import cfg
    user = await get_current_user_async(request)
    if not user:
        return HTMLResponse(status_code=302, headers={"Location": "/auth/login?next=/admin"})
    if not user.get("is_admin"):
        return HTMLResponse(status_code=403, content="<h1>403 Forbidden</h1><p>Admin access only.</p>")
    return templates.TemplateResponse("admin.html", {"request": request, "user": user})


@app.get("/profile", response_class=HTMLResponse)
async def profile_page(request: Request):
    from app.core.auth import get_current_user_async
    user = await get_current_user_async(request)
    if not user:
        return HTMLResponse(status_code=302, headers={"Location": "/auth/login?next=/profile"})
    return templates.TemplateResponse("profile.html", {"request": request, "user": user})


@app.get("/publish", response_class=HTMLResponse)
async def publish_page(request: Request):
    from app.core.auth import get_current_user
    from app.core.db import get_db
    user = get_current_user(request)
    if not user:
        return HTMLResponse(status_code=302, headers={"Location": "/auth/login?next=/publish"})
    # Check ToS accepted
    async with get_db() as db:
        async with db.execute(
            "SELECT tos_accepted FROM users WHERE github_id=?", [user["github_id"]]
        ) as cur:
            row = await cur.fetchone()
        if not row or not row[0]:
            return HTMLResponse(status_code=302, headers={"Location": "/terms?accept=required&next=/publish"})
    return templates.TemplateResponse("publish.html", {
        "request": request,
        "user": user,
        "base_url": cfg.BASE_URL,
    })
