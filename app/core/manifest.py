"""
Manifest fetching, validation, and hash verification.
"""
import json
import re
import hashlib
import ipaddress
import socket
import urllib.request
import urllib.error
from typing import Optional

REQUIRED_FIELDS = {"name", "version", "description", "author", "download_url", "hash_sha256"}
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9\-]{0,62}[a-z0-9]$")
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")
MAX_MANIFEST_SIZE = 64 * 1024   # 64 KB
MAX_PACK_SIZE     = 50 * 1024 * 1024  # 50 MB


class ManifestError(Exception):
    pass


def _check_ssrf(url: str) -> None:
    """Block requests to private/loopback/link-local addresses (SSRF protection)."""
    parsed = urllib.request.urlparse if hasattr(urllib.request, "urlparse") else None
    import urllib.parse
    p = urllib.parse.urlparse(url)
    host = p.hostname
    if not host:
        raise ManifestError("Invalid URL: no hostname")
    # Resolve hostname to IP
    try:
        addr = socket.getaddrinfo(host, None, socket.AF_UNSPEC)[0][4][0]
        ip = ipaddress.ip_address(addr)
    except Exception:
        raise ManifestError(f"Cannot resolve hostname: {host}")
    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
        raise ManifestError(f"URL resolves to a private/internal address — not allowed")


def fetch_json(url: str, max_bytes: int = MAX_MANIFEST_SIZE) -> dict:
    _check_ssrf(url)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mnemo-Tracker/1.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            data = r.read(max_bytes)
        return json.loads(data)
    except urllib.error.HTTPError as e:
        raise ManifestError(f"HTTP {e.code} fetching {url}")
    except urllib.error.URLError as e:
        raise ManifestError(f"Network error: {e.reason}")
    except json.JSONDecodeError as e:
        raise ManifestError(f"Invalid JSON: {e}")


def validate_manifest(m: dict) -> dict:
    missing = REQUIRED_FIELDS - set(m.keys())
    if missing:
        raise ManifestError(f"Missing required fields: {missing}")

    name = m["name"]
    if not NAME_RE.match(name):
        raise ManifestError(f"Invalid name '{name}': lowercase, hyphens, 2-64 chars")

    version = m["version"]
    if not SEMVER_RE.match(version):
        raise ManifestError(f"Invalid version '{version}': must be MAJOR.MINOR.PATCH")

    if not m["download_url"].startswith(("https://", "http://")):
        raise ManifestError("download_url must be http(s)")

    sha = m["hash_sha256"]
    if not re.match(r"^[a-f0-9]{64}$", sha):
        raise ManifestError("hash_sha256 must be 64-char hex")

    # Normalize optional fields
    m.setdefault("tags", [])
    m.setdefault("agent_compat", [])
    m.setdefault("model_compat", [])
    m.setdefault("os_compat", ["any"])
    m.setdefault("category", "other")
    m.setdefault("depends", [])
    m.setdefault("entry", "skills/main.md")
    m.setdefault("license", "MIT")

    # Validate category
    VALID_CATEGORIES = {"inference", "training", "devops", "coding", "research",
                        "media", "data", "security", "productivity", "other"}
    if m["category"] not in VALID_CATEGORIES:
        m["category"] = "other"

    # Validate os_compat values
    VALID_OS = {"linux", "windows", "macos", "any"}
    m["os_compat"] = [o for o in m["os_compat"] if o in VALID_OS] or ["any"]

    # Validate agent_compat values
    VALID_AGENTS = {"hermes", "openclaw", "nemoclaw", "claude-code", "cursor", "cline", "any"}
    m["agent_compat"] = [a for a in m["agent_compat"] if a in VALID_AGENTS]

    # Validate model_compat values
    VALID_MODELS = {"claude", "gpt", "gemini", "llama", "mistral", "qwen", "deepseek", "any"}
    m["model_compat"] = [x for x in m["model_compat"] if x in VALID_MODELS]

    return m


def verify_download(url: str, expected_sha256: str) -> int:
    """Download file, verify hash, return size in bytes."""
    _check_ssrf(url)
    req = urllib.request.Request(url, headers={"User-Agent": "Mnemo-Tracker/1.0"})
    h = hashlib.sha256()
    size = 0
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                h.update(chunk)
                size += len(chunk)
                if size > MAX_PACK_SIZE:
                    raise ManifestError("Pack exceeds 50 MB limit")
    except urllib.error.HTTPError as e:
        raise ManifestError(f"HTTP {e.code} downloading pack")
    except urllib.error.URLError as e:
        raise ManifestError(f"Network error downloading pack: {e.reason}")

    actual = h.hexdigest()
    if actual != expected_sha256:
        raise ManifestError(f"Hash mismatch: expected {expected_sha256[:16]}... got {actual[:16]}...")
    return size


def check_url_alive(url: str) -> bool:
    """Quick HEAD check."""
    try:
        req = urllib.request.Request(url, method="HEAD",
                                     headers={"User-Agent": "Mnemo-Tracker/1.0"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status < 400
    except Exception:
        return False
