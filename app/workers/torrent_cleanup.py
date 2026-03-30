"""
Torrent cleanup worker — runs every hour via cron container.

- Finds packs where torrent_expires_at < NOW()
- Removes seed from transmission
- Deletes .tar.gz file from /app/data/static/packs/
- Clears bt_magnet and torrent_expires_at in DB
"""
import asyncio
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import aiosqlite
from datetime import datetime
from app.core.db import DB_PATH

PACKS_DIR = Path("/app/data/static/packs")


def _remove_bt_seed(bt_magnet: str):
    """Remove from transmission (best-effort, no crash if unavailable)."""
    try:
        from app.core.torrent import remove_from_transmission
        remove_from_transmission(bt_magnet, delete_data=False)
    except Exception as e:
        print(f"  [warn] transmission remove failed: {e}")


async def run():
    now = datetime.utcnow().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        await db.execute("PRAGMA foreign_keys=ON")

        async with db.execute("""
            SELECT id, name, version, bt_magnet, torrent_expires_at, download_url
            FROM packs
            WHERE torrent_expires_at IS NOT NULL
              AND torrent_expires_at < ?
        """, [now]) as cur:
            expired = await cur.fetchall()

        print(f"[torrent_cleanup] {len(expired)} expired seeds found")

        for row in expired:
            pid = row["id"]
            name = f"{row['name']}-{row['version']}"
            bt_magnet = row["bt_magnet"]
            print(f"  Cleaning {name}...")

            # 1. Stop seeding
            if bt_magnet:
                _remove_bt_seed(bt_magnet)

            # 2. Delete .tar.gz file
            fname = f"{name}.tar.gz"
            fpath = PACKS_DIR / fname
            if fpath.exists():
                fpath.unlink()
                print(f"  Deleted {fpath}")
            else:
                print(f"  File not found (already gone): {fpath}")

            # 3. Clear BT fields in DB
            await db.execute("""
                UPDATE packs
                SET bt_magnet=NULL, torrent_expires_at=NULL
                WHERE id=?
            """, [pid])

        await db.commit()
        print(f"[torrent_cleanup] done")


if __name__ == "__main__":
    asyncio.run(run())
