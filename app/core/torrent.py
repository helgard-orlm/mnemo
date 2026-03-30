"""
BitTorrent integration — create .torrent files and manage transmission seeds.

Flow:
  1. pack file uploaded to /app/data/static/packs/
  2. create_torrent(pack_path) → .torrent file + bt_magnet string
  3. add_to_transmission(torrent_path) → starts seeding immediately
  4. After 24h: remove_seed(bt_magnet) + unlink pack file
"""
import hashlib
import json
import os
import re
import subprocess
import urllib.request
from pathlib import Path

TRANSMISSION_URL = "http://127.0.0.1:9091/transmission/rpc"
TRANSMISSION_TIMEOUT = 10
TRACKERS = [
    "udp://tracker.opentrackr.org:1337/announce",
    "udp://open.stealth.si:80/announce",
    "udp://tracker.torrent.eu.org:451/announce",
]
TORRENT_DIR = Path("/app/data/torrents")
SEED_DIR = Path("/app/data/static/packs")


def _session_id() -> str:
    """Get X-Transmission-Session-Id via the 409 handshake."""
    req = urllib.request.Request(TRANSMISSION_URL, data=b"{}", method="POST")
    try:
        urllib.request.urlopen(req, timeout=TRANSMISSION_TIMEOUT)
    except urllib.error.HTTPError as e:
        if e.code == 409:
            return e.headers.get("X-Transmission-Session-Id", "")
        raise
    return ""


def _rpc(method: str, arguments: dict) -> dict:
    """Call Transmission RPC."""
    sid = _session_id()
    body = json.dumps({"method": method, "arguments": arguments}).encode()
    req = urllib.request.Request(
        TRANSMISSION_URL, data=body, method="POST",
        headers={"Content-Type": "application/json", "X-Transmission-Session-Id": sid},
    )
    with urllib.request.urlopen(req, timeout=TRANSMISSION_TIMEOUT) as r:
        return json.loads(r.read())


def create_torrent(pack_path: Path) -> tuple[Path, str]:
    """
    Create a .torrent for pack_path using mktorrent.
    Returns (torrent_path, bt_magnet_string).
    """
    TORRENT_DIR.mkdir(parents=True, exist_ok=True)
    torrent_path = TORRENT_DIR / (pack_path.name + ".torrent")

    tracker_args = []
    for t in TRACKERS:
        tracker_args += ["-a", t]

    result = subprocess.run(
        ["mktorrent", "-l", "18", *tracker_args, "-o", str(torrent_path), str(pack_path)],
        capture_output=True, text=True, timeout=30,
    )
    if result.returncode != 0:
        raise RuntimeError(f"mktorrent failed: {result.stderr}")

    # Extract info hash from torrent file (SHA1 of bencoded info dict)
    info_hash = _torrent_info_hash(torrent_path)
    display_name = pack_path.stem  # e.g. bitnet-install-1.0.0

    tracker_params = "&".join(f"tr={urllib.parse.quote(t)}" for t in TRACKERS)
    bt_magnet = (
        f"magnet:?xt=urn:btih:{info_hash}"
        f"&dn={urllib.parse.quote(display_name)}"
        f"&{tracker_params}"
    )
    return torrent_path, bt_magnet


def _torrent_info_hash(torrent_path: Path) -> str:
    """Parse .torrent bencode and return hex SHA1 of the info dict."""
    data = torrent_path.read_bytes()
    # Find info dict boundaries via simple bencode scan
    idx = data.find(b"4:info")
    if idx == -1:
        raise ValueError("No info key in torrent file")
    info_start = idx + 6  # skip "4:info"
    # Find end of info dict — walk bencode from info_start
    info_bytes = _extract_bencode_value(data, info_start)
    return hashlib.sha1(info_bytes).hexdigest()


def _extract_bencode_value(data: bytes, start: int) -> bytes:
    """Return the raw bytes of a single bencoded value starting at offset."""
    c = chr(data[start])
    if c == "d":
        # dict: d...e
        end = _find_bencode_end(data, start)
        return data[start:end + 1]
    elif c == "l":
        end = _find_bencode_end(data, start)
        return data[start:end + 1]
    elif c == "i":
        end = data.index(b"e", start)
        return data[start:end + 1]
    elif c.isdigit():
        colon = data.index(b":", start)
        length = int(data[start:colon])
        return data[start:colon + 1 + length]
    raise ValueError(f"Unknown bencode type at {start}: {c!r}")


def _find_bencode_end(data: bytes, start: int) -> int:
    """Find the closing 'e' for a dict or list starting at start."""
    i = start + 1
    while i < len(data):
        c = chr(data[i])
        if c == "e":
            return i
        elif c in ("d", "l"):
            i = _find_bencode_end(data, i) + 1
        elif c == "i":
            i = data.index(b"e", i + 1) + 1
        elif c.isdigit():
            colon = data.index(b":", i)
            length = int(data[i:colon])
            i = colon + 1 + length
        else:
            raise ValueError(f"Unknown bencode char {c!r} at {i}")
    raise ValueError("Unterminated bencode dict/list")


def add_to_transmission(torrent_path: Path, pack_path: Path) -> int:
    """
    Add torrent to transmission for seeding.
    pack_path parent dir is used as download-dir (file already there).
    Returns transmission torrent id.
    """
    import base64
    torrent_b64 = base64.b64encode(torrent_path.read_bytes()).decode()
    # CRITICAL: use SEED_DIR as download-dir, not pack_path.parent.
    # pack_path.parent may be a host path (e.g. /docker/mnemo2/data/static/packs)
    # when called from admin scripts, but Transmission container always mounts
    # the packs dir at /app/data/static/packs. Using SEED_DIR ensures consistency.
    resp = _rpc("torrent-add", {
        "metainfo": torrent_b64,
        "download-dir": str(SEED_DIR),
        "paused": False,
    })
    result = resp.get("arguments", {})
    added = result.get("torrent-added") or result.get("torrent-duplicate")
    if not added:
        raise RuntimeError(f"transmission add failed: {resp}")
    return added["id"]


def remove_from_transmission(bt_magnet: str, delete_data: bool = False):
    """Remove torrent from transmission by info hash extracted from magnet."""
    m = re.search(r"btih:([0-9a-fA-F]{40})", bt_magnet)
    if not m:
        return
    info_hash = m.group(1).lower()

    # Find torrent id by hash
    resp = _rpc("torrent-get", {"fields": ["id", "hashString"]})
    torrents = resp.get("arguments", {}).get("torrents", [])
    for t in torrents:
        if t.get("hashString", "").lower() == info_hash:
            _rpc("torrent-remove", {"ids": [t["id"]], "delete-local-data": delete_data})
            return


# Need urllib.parse for quote
import urllib.parse
