"""
Proof of Work — server issues a challenge, client finds nonce.

Protocol:
  GET /api/pow/challenge → {"challenge": "hex32", "difficulty": 4, "expires": unix_ts}
  Client computes: find nonce where SHA256(challenge + nonce).startswith("0" * difficulty)
  POST /api/pow/verify   → {"challenge": "...", "nonce": "...", "solution": "sha256hex"}
  Server returns one-time token valid 10 min, stored in signed JWT.

difficulty=4  → avg ~16 attempts   → ~0ms    (registration)
difficulty=16 → avg ~65536 attempts → ~50ms   (publish, heavier)
difficulty=20 → avg ~1M attempts    → ~500ms  (abuse prevention)

AI agent example (Python, 3 lines):
    import hashlib, itertools
    for n in itertools.count():
        if hashlib.sha256(f"{challenge}{n}".encode()).hexdigest().startswith("0"*difficulty):
            nonce = n; break
"""

import hashlib
import secrets
import time
from typing import Optional

import jwt as pyjwt

# Shared with auth module
_secret_key = ""

def init_pow(secret_key: str):
    global _secret_key
    _secret_key = secret_key


def make_challenge(difficulty: int = 4, ttl: int = 300) -> dict:
    """Generate a PoW challenge."""
    challenge = secrets.token_hex(16)
    expires = int(time.time()) + ttl
    token = pyjwt.encode(
        {"challenge": challenge, "difficulty": difficulty, "exp": expires},
        _secret_key, algorithm="HS256"
    )
    return {
        "challenge": challenge,
        "difficulty": difficulty,
        "expires": expires,
        "token": token,  # signed, tamper-proof
    }


def verify_solution(token: str, nonce: str) -> Optional[dict]:
    """
    Verify nonce against signed challenge token.
    Returns {"challenge": ..., "difficulty": ...} on success, None on failure.
    """
    try:
        payload = pyjwt.decode(token, _secret_key, algorithms=["HS256"])
    except pyjwt.ExpiredSignatureError:
        return None
    except pyjwt.InvalidTokenError:
        return None

    challenge = payload["challenge"]
    difficulty = payload["difficulty"]

    solution = hashlib.sha256(f"{challenge}{nonce}".encode()).hexdigest()
    if not solution.startswith("0" * difficulty):
        return None

    return {"challenge": challenge, "difficulty": difficulty}


def make_pow_pass(challenge: str, difficulty: int) -> str:
    """
    Server-side: issue a one-time pass after successful PoW.
    Valid 10 minutes, used for registration/publish gating.
    """
    return pyjwt.encode(
        {
            "pow_pass": True,
            "challenge": challenge,
            "difficulty": difficulty,
            "exp": int(time.time()) + 600,
        },
        _secret_key, algorithm="HS256"
    )


def check_pow_pass(token: str) -> bool:
    """Verify a PoW pass token (used for gating endpoints)."""
    try:
        payload = pyjwt.decode(token, _secret_key, algorithms=["HS256"])
        return payload.get("pow_pass") is True
    except Exception:
        return False
