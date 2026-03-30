"""
Moderation helpers — status constants, report schema, Telegram notifications.
"""
import json
import urllib.request
from app.core.config import cfg

class ModerationStatus:
    PENDING  = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"

# Checks the moderator performs (sent in report JSON)
MODERATION_CHECKS = [
    "pii",            # personal email, phone, real name + private data
    "credentials",    # API keys, tokens, passwords, private IPs embedded in instructions
    "malicious",      # rm -rf /, curl|bash unknown domains, reverse shells, crypto miners
    "deception",      # instructions that lie to the agent about what they do
    "social_eng",     # tricks agent into stealing user credentials or exfiltrating data
    "legal",          # instructions for clearly illegal activity
    "off_topic",      # pack claims to be one thing but instructs something unrelated
]

def send_telegram(message: str):
    """Fire-and-forget Telegram notification to the admin."""
    token = cfg.TELEGRAM_BOT_TOKEN
    chat_id = cfg.TELEGRAM_CHAT_ID
    if not token or not chat_id:
        print(f"[TELEGRAM — not configured]\n{message}")
        return
    try:
        payload = json.dumps({
            "chat_id": chat_id,
            "text": message,
            "parse_mode": "HTML"
        }).encode()
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        urllib.request.urlopen(req, timeout=10)
    except Exception as e:
        print(f"[TELEGRAM ERROR] {e}")


def notify_new_submission(pack_name: str, version: str, author: str, pack_id: int):
    send_telegram(
        f"📦 <b>New pack submitted for review</b>\n"
        f"Name: <code>{pack_name} v{version}</code>\n"
        f"Author: <code>{author}</code>\n"
        f"ID: {pack_id}\n\n"
        f"Run moderator to review:\n"
        f"<code>python3 moderator.py</code>"
    )


def notify_moderation_result(pack_name: str, version: str, status: str,
                              summary: str, author_email: str = ""):
    icon = "✅" if status == ModerationStatus.APPROVED else "❌"
    send_telegram(
        f"{icon} <b>Moderation result: {status.upper()}</b>\n"
        f"Pack: <code>{pack_name} v{version}</code>\n"
        f"Summary: {summary[:300]}"
    )
