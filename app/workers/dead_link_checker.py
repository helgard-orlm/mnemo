"""
Dead link checker — runs daily via cron.
HEAD-checks all pack download_urls, marks dead after 30 consecutive days.
"""
import asyncio
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import aiosqlite
from datetime import datetime, timedelta
from app.core.manifest import check_url_alive
from app.core.db import DB_PATH

DEAD_AFTER_DAYS = 30


async def run():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        await db.execute("PRAGMA foreign_keys=ON")

        # Get all packs not yet permanently dead
        async with db.execute("""
            SELECT id, name, version, download_url, fail_count, last_checked
            FROM packs
            WHERE dead_since IS NULL
        """) as cur:
            packs = await cur.fetchall()

        print(f"Checking {len(packs)} packs...")
        alive_count = 0
        dead_count = 0

        for pack in packs:
            pid = pack["id"]
            url = pack["download_url"]
            is_alive = check_url_alive(url)
            now = datetime.utcnow().isoformat()

            if is_alive:
                # Reset fail counter
                await db.execute("""
                    UPDATE packs SET last_checked=?, fail_count=0 WHERE id=?
                """, [now, pid])
                alive_count += 1
            else:
                fail_count = (pack["fail_count"] or 0) + 1
                await db.execute("""
                    UPDATE packs SET last_checked=?, fail_count=? WHERE id=?
                """, [now, fail_count, pid])
                dead_count += 1
                print(f"  FAIL ({fail_count}/{DEAD_AFTER_DAYS}): {pack['name']}@{pack['version']} — {url}")

                if fail_count >= DEAD_AFTER_DAYS:
                    await db.execute("""
                        UPDATE packs SET dead_since=? WHERE id=?
                    """, [now, pid])
                    print(f"  MARKED DEAD: {pack['name']}@{pack['version']}")

        await db.commit()

    print(f"Done. Alive: {alive_count}, failing: {dead_count}")


if __name__ == "__main__":
    asyncio.run(run())
