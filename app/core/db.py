import aiosqlite
import json
from pathlib import Path
from app.models import SCHEMA

DB_PATH = Path("/app/data/mnemo2.db")


from contextlib import asynccontextmanager

@asynccontextmanager
async def get_db():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        await db.execute("PRAGMA journal_mode=WAL")
        await db.execute("PRAGMA foreign_keys=ON")
        yield db


async def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript(SCHEMA)
        await db.commit()


def row_to_dict(row) -> dict:
    if row is None:
        return None
    d = dict(row)
    for field in ("tags", "agent_compat", "model_compat", "os_compat", "depends"):
        if field in d and isinstance(d[field], str):
            try:
                d[field] = json.loads(d[field])
            except Exception:
                d[field] = []
    return d
