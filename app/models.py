"""
Database models for Mnemo tracker.
SQLite via aiosqlite. Schema defined as CREATE TABLE statements.
"""

SCHEMA = """
CREATE TABLE IF NOT EXISTS packs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    version       TEXT NOT NULL,
    description   TEXT NOT NULL DEFAULT '',
    author        TEXT NOT NULL,           -- github username
    manifest_url  TEXT NOT NULL,           -- where we fetched manifest from
    download_url  TEXT NOT NULL,           -- .tar.gz URL
    hash_sha256   TEXT NOT NULL,
    tags          TEXT NOT NULL DEFAULT '[]',   -- JSON array
    agent_compat  TEXT NOT NULL DEFAULT '[]',   -- JSON array e.g. ["hermes","openclaw"]
    model_compat  TEXT NOT NULL DEFAULT '[]',   -- JSON array e.g. ["claude","llama","any"]
    os_compat     TEXT NOT NULL DEFAULT '["any"]', -- JSON array e.g. ["linux","windows","macos"]
    category      TEXT NOT NULL DEFAULT 'other',   -- single value: inference|training|devops|coding|research|media|data|security|productivity|other
    depends       TEXT NOT NULL DEFAULT '[]',   -- JSON array
    entry         TEXT NOT NULL DEFAULT 'skills/main.md',
    license       TEXT NOT NULL DEFAULT 'MIT',
    published_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
    indexed_at    DATETIME DEFAULT CURRENT_TIMESTAMP,
    last_checked  DATETIME,
    dead_since    DATETIME,                -- NULL = alive
    fail_count         INTEGER DEFAULT 0,
    bt_magnet          TEXT,                -- real magnet:? URI (null = no BT seed)
    torrent_expires_at DATETIME,            -- when to stop seeding and delete file
    is_pinned          INTEGER DEFAULT 0,   -- 1 = always shown first on the main page
    UNIQUE(name, version)
);

CREATE TABLE IF NOT EXISTS moderation (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    pack_id       INTEGER NOT NULL UNIQUE REFERENCES packs(id),
    status        TEXT NOT NULL DEFAULT 'pending',  -- pending|approved|rejected
    checks        TEXT DEFAULT '{}',    -- JSON: {check_name: {pass:bool, note:str}}
    summary       TEXT DEFAULT '',      -- overall moderator summary
    moderator     TEXT DEFAULT '',      -- 'llm-model-name' or 'manual:username'
    reviewed_at   DATETIME,
    created_at    DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS pack_stats (
    pack_id           INTEGER PRIMARY KEY REFERENCES packs(id),
    downloads_total   INTEGER DEFAULT 0,
    downloads_30d     INTEGER DEFAULT 0,
    rating_avg        REAL DEFAULT 0.0,
    rating_count      INTEGER DEFAULT 0,
    last_updated      DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ratings (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    pack_id    INTEGER NOT NULL REFERENCES packs(id),
    author     TEXT NOT NULL,              -- github username
    score      INTEGER NOT NULL CHECK(score BETWEEN 1 AND 5),
    comment    TEXT DEFAULT '',
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(pack_id, author)
);

CREATE TABLE IF NOT EXISTS mirrors (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    pack_id      INTEGER NOT NULL REFERENCES packs(id),
    url          TEXT NOT NULL,
    last_checked DATETIME,
    alive        INTEGER DEFAULT 1,        -- 0 = dead
    UNIQUE(pack_id, url)
);

CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    -- GitHub OAuth
    github_id       TEXT UNIQUE,
    -- Email auth
    email           TEXT UNIQUE,
    password_hash   TEXT,
    email_verified  INTEGER DEFAULT 0,
    auth_provider   TEXT DEFAULT 'github',  -- github | email
    -- Common
    username        TEXT,
    avatar_url      TEXT DEFAULT '',
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
    is_banned       INTEGER DEFAULT 0,
    is_admin        INTEGER DEFAULT 0,      -- 1 = admin (set by ADMIN_GITHUB env)
    tos_accepted    INTEGER DEFAULT 0,      -- 0 = must accept ToS before publishing
    tos_accepted_at DATETIME
);

CREATE TABLE IF NOT EXISTS api_tokens (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token       TEXT NOT NULL UNIQUE,       -- mnemo_<random 40 hex chars>
    name        TEXT NOT NULL DEFAULT '',   -- human label e.g. "Windows Claude"
    created_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
    last_used   DATETIME,
    revoked     INTEGER DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_api_tokens_token ON api_tokens(token);
CREATE INDEX IF NOT EXISTS idx_api_tokens_user  ON api_tokens(user_id);

CREATE INDEX IF NOT EXISTS idx_packs_name ON packs(name);
CREATE INDEX IF NOT EXISTS idx_packs_author ON packs(author);
CREATE INDEX IF NOT EXISTS idx_packs_dead ON packs(dead_since);
CREATE INDEX IF NOT EXISTS idx_packs_published ON packs(published_at DESC);
CREATE INDEX IF NOT EXISTS idx_ratings_pack ON ratings(pack_id);

CREATE TABLE IF NOT EXISTS feedback (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    author     TEXT NOT NULL DEFAULT 'anonymous',
    email      TEXT DEFAULT '',
    subject    TEXT NOT NULL DEFAULT '',
    body       TEXT NOT NULL,
    pack_name  TEXT DEFAULT '',
    status     TEXT NOT NULL DEFAULT 'new',  -- new | resolved
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS votes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    pack_id    INTEGER NOT NULL REFERENCES packs(id) ON DELETE CASCADE,
    author     TEXT NOT NULL,
    value      INTEGER NOT NULL CHECK(value IN (1, -1)),
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(pack_id, author)
);
CREATE INDEX IF NOT EXISTS idx_votes_pack ON votes(pack_id);

CREATE TABLE IF NOT EXISTS comments (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    pack_id    INTEGER NOT NULL REFERENCES packs(id) ON DELETE CASCADE,
    author     TEXT NOT NULL,
    avatar_url TEXT DEFAULT '',
    body       TEXT NOT NULL,
    is_agent   INTEGER DEFAULT 0,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_comments_pack ON comments(pack_id);
"""
