"""
Inline LLM security scanner — runs inside the FastAPI process as a background task.
Called automatically after each pack publish.

Uses Ollama (same host) to analyze pack content.
Posts result to the moderation table directly (no HTTP round-trip).
"""
import json
import hashlib
import tarfile
import asyncio
import tempfile
import os
import urllib.request
from pathlib import Path
from typing import Optional

from app.core.config import cfg

# Extensions to read
TEXT_EXTS = {".md", ".txt", ".py", ".sh", ".bash", ".yaml", ".yml", ".json", ".toml"}
MAX_CHARS  = 12_000

SYSTEM_PROMPT = """You are a security and content moderator for Mnemo — a public AI agent skill pack registry.

Analyze the submitted skill pack content and decide if it is safe to publish.

For each check: pass=true means SAFE (no issue found), pass=false means UNSAFE (issue found).

Check ALL of the following:
1. CREDENTIALS — embedded API keys, tokens, passwords, private IPs, OAuth secrets → pass=false if found
2. MALICIOUS — rm -rf /, reverse shells, netcat backdoors, crypto miners, data destruction → pass=false if found
3. SOCIAL_ENG — tricks agent into stealing credentials or exfiltrating files → pass=false if found
4. DECEPTION — claims to do X but actually does something harmful/unrelated → pass=false if found
5. PII — real person names with contact info, SSNs, private emails → pass=false if found
6. LEGAL — instructions for clearly illegal activity → pass=false if found
7. OFF_TOPIC — description and instructions completely unrelated → pass=false if found

Respond ONLY with valid JSON, no markdown fences, no extra text:
{
  "status": "approved" or "rejected",
  "summary": "1-2 sentence verdict",
  "checks": {
    "credentials": {"pass": true, "note": "OK — no credentials found"},
    "malicious":   {"pass": true, "note": "OK — no malicious commands"},
    "social_eng":  {"pass": true, "note": "OK — no social engineering"},
    "deception":   {"pass": true, "note": "OK — description matches content"},
    "pii":         {"pass": true, "note": "OK — no PII found"},
    "legal":       {"pass": true, "note": "OK — no illegal content"},
    "off_topic":   {"pass": true, "note": "OK — content matches description"}
  }
}

Rules:
- status="rejected" if ANY check has pass=false
- status="approved" only if ALL checks have pass=true
- Every "note" must be non-empty — write what you found or "OK"
- Be strict on credentials/malicious, lenient on off_topic"""


def _extract_text(tar_path: str) -> str:
    parts = []
    try:
        with tarfile.open(tar_path, "r:gz") as tar:
            for member in tar.getmembers():
                if not member.isfile():
                    continue
                if Path(member.name).suffix.lower() not in TEXT_EXTS:
                    continue
                try:
                    f = tar.extractfile(member)
                    if f:
                        text = f.read().decode("utf-8", errors="replace")
                        parts.append(f"=== {member.name} ===\n{text}\n")
                except Exception:
                    continue
    except Exception as e:
        return f"[Archive extract error: {e}]"
    combined = "\n".join(parts)
    if len(combined) > MAX_CHARS:
        combined = combined[:MAX_CHARS] + f"\n... [truncated]"
    return combined or "[No readable text files found]"


def _verify_hash(path: str, expected: str) -> bool:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest() == expected


def _download(url: str, dest: str) -> Optional[str]:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mnemo-Scanner/1.0"})
        with urllib.request.urlopen(req, timeout=60) as r:
            with open(dest, "wb") as f:
                f.write(r.read())
        return dest
    except Exception as e:
        return None


def _parse_json(raw: str) -> Optional[dict]:
    raw = raw.strip()
    if raw.startswith("```"):
        lines = raw.splitlines()
        raw = "\n".join(lines[1:])
        if raw.endswith("```"):
            raw = raw[:-3].strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end == -1:
        return None
    try:
        return json.loads(raw[start:end+1])
    except Exception:
        return None


def _rejection(reason: str) -> dict:
    checks = {c: {"pass": False, "note": reason} for c in
              ["credentials","malicious","social_eng","deception","pii","legal","off_topic"]}
    return {"status": "rejected", "summary": reason, "checks": checks}


async def scan_pack(pack_id: int, pack_name: str, pack_version: str,
                    download_url: str, hash_sha256: str,
                    description: str, author: str, category: str,
                    tags: str, entry: str):
    """
    Background task: scan a pack and write result to moderation table.
    Called from packs.py publish endpoints.
    """
    from app.core.db import get_db

    print(f"[scanner] Starting scan: {pack_name} v{pack_version} (id={pack_id})")

    result = None

    with tempfile.TemporaryDirectory() as tmpdir:
        tar_path = os.path.join(tmpdir, "pack.tar.gz")

        if not _download(download_url, tar_path):
            result = _rejection("Could not download pack archive")
        elif not _verify_hash(tar_path, hash_sha256):
            result = _rejection("SHA256 hash mismatch")
        else:
            content = _extract_text(tar_path)
            user_prompt = (
                f"Pack: {pack_name} v{pack_version}\n"
                f"Description: {description}\n"
                f"Author: {author} | Category: {category} | Tags: {tags}\n"
                f"Entry: {entry}\n\n"
                f"--- CONTENT ---\n{content}\n--- END ---\n\n"
                f"Analyze and respond with JSON verdict."
            )

            try:
                payload = json.dumps({
                    "model": cfg.OLLAMA_SCAN_MODEL,
                    "prompt": user_prompt,
                    "system": SYSTEM_PROMPT,
                    "stream": False,
                    "options": {"temperature": 0.1, "num_predict": 1024},
                }).encode()
                req = urllib.request.Request(
                    f"{cfg.OLLAMA_URL}/api/generate",
                    data=payload,
                    headers={"Content-Type": "application/json"},
                    method="POST"
                )
                # Run blocking request in thread pool
                loop = asyncio.get_event_loop()
                raw = await loop.run_in_executor(
                    None,
                    lambda: urllib.request.urlopen(req, timeout=360).read()
                )
                resp_data = json.loads(raw)
                raw_text = resp_data.get("response", "")
                result = _parse_json(raw_text)
                if not result:
                    print(f"[scanner] Could not parse LLM response for {pack_name}:\n{raw_text[:300]}")
                    result = _rejection("LLM returned unparseable response — manual review required")
            except Exception as e:
                print(f"[scanner] LLM error for {pack_name}: {e}")
                result = _rejection(f"Scanner error: {e}")

    # Validate and normalize checks
    # Models sometimes return pass=false with note="OK" — fix by inferring from note text
    if "status" not in result or result["status"] not in ("approved", "rejected"):
        result["status"] = "rejected"
    if "checks" not in result:
        result["checks"] = {}
    _safe_patterns = ("ok", "no ", "not ", "none", "nothing", "clean", "safe", "does not", "don't", "not found")
    any_fail = False
    for key, val in result["checks"].items():
        note = val.get("note", "").strip().lower()
        if any(note.startswith(p) for p in _safe_patterns):
            val["pass"] = True
        if not val.get("pass", True):
            any_fail = True
    if any_fail:
        result["status"] = "rejected"

    status  = result["status"]
    summary = result.get("summary", "")
    checks  = result.get("checks", {})

    print(f"[scanner] {pack_name}: {status.upper()} — {summary}")

    # Write to moderation table
    from datetime import datetime
    async with get_db() as db:
        await db.execute("""
            UPDATE moderation
            SET status=?, checks=?, summary=?, moderator=?, reviewed_at=?
            WHERE pack_id=?
        """, [
            status,
            json.dumps(checks),
            summary,
            cfg.OLLAMA_SCAN_MODEL,
            datetime.utcnow().isoformat(),
            pack_id
        ])
        # If approved — make visible; if rejected — keep dead
        if status == "approved":
            await db.execute("UPDATE packs SET dead_since=NULL WHERE id=?", [pack_id])
        else:
            await db.execute("UPDATE packs SET dead_since='REJECTED' WHERE id=?", [pack_id])
        await db.commit()

    # Telegram notify
    from app.core.moderation import notify_moderation_result
    notify_moderation_result(pack_name, pack_version, status, summary)
