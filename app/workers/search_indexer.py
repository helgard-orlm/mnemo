"""
Sync live packs to Meilisearch for fast full-text search.
Runs after publish and daily via cron.
"""
import asyncio
import json
import sys
import urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import aiosqlite
from app.core.db import DB_PATH
from app.core.config import cfg

INDEX_NAME = "mnemo_packs"


def ms_request(method: str, path: str, body=None):
    url = f"{cfg.MEILISEARCH_URL}/{path}"
    data = json.dumps(body).encode() if body else None
    headers = {"Content-Type": "application/json"}
    if cfg.MEILISEARCH_KEY:
        headers["Authorization"] = f"Bearer {cfg.MEILISEARCH_KEY}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


async def sync():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("""
            SELECT p.id, p.name, p.version, p.description, p.author,
                   p.tags, p.agent_compat, p.license, p.published_at,
                   s.downloads_total, s.rating_avg
            FROM packs p
            LEFT JOIN pack_stats s ON s.pack_id = p.id
            WHERE p.dead_since IS NULL
        """) as cur:
            rows = await cur.fetchall()

    documents = []
    for row in rows:
        d = dict(row)
        for field in ("tags", "agent_compat"):
            if isinstance(d[field], str):
                try:
                    d[field] = json.loads(d[field])
                except Exception:
                    d[field] = []
        documents.append(d)

    if not documents:
        print("No live packs to index")
        return

    # Ensure index exists
    try:
        ms_request("POST", "indexes", {"uid": INDEX_NAME, "primaryKey": "id"})
    except Exception:
        pass  # Already exists

    # Configure searchable attributes
    try:
        ms_request("PUT", f"indexes/{INDEX_NAME}/settings/searchable-attributes",
                   ["name", "description", "tags", "author", "agent_compat"])
        ms_request("PUT", f"indexes/{INDEX_NAME}/settings/filterable-attributes",
                   ["tags", "agent_compat", "author"])
        ms_request("PUT", f"indexes/{INDEX_NAME}/settings/sortable-attributes",
                   ["downloads_total", "rating_avg", "published_at"])
    except Exception as e:
        print(f"Settings warning: {e}")

    # Add/update documents
    result = ms_request("POST", f"indexes/{INDEX_NAME}/documents", documents)
    print(f"Indexed {len(documents)} packs. Task: {result.get('taskUid')}")


if __name__ == "__main__":
    asyncio.run(sync())
