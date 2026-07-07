"""Normalized public content export (Defender / Omar request, issue #1).

The ORI Discord is treated as public content. Per the agreed boundary
(2026-07-07), identity is the *pseudonymous Discord handle*
(``display_name``), not a synthetic anon label. Numeric user IDs and raw
member records stay out of the published export; message text and the
pseudonymous handle are published by design (content is for a central
ORI brain-dump).

Output is shaped to mirror Defender's CA archive so Discord / Slack /
Twitter / Signal / WhatsApp can all feed one consumer. The exact mirror
schema is flagged for Defender confirmation (the CA archive was
unreachable at build time).

Run via the CLI:

    beamline-discord export-content --root <private export> --out <public repo>

Files written under ``data/public/content/`` (public repo) and
``data/content/`` (private export, full content):

    archive.json           full history, Defender-mirror shape
    recent_24h.json        last 24h window
    recent_7d.json         last 7d window
    archive_public_safe.json   no message text (privacy fallback)
"""

from __future__ import annotations

import json
import hashlib
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

WINDOW_24H = timedelta(hours=24)
WINDOW_7D = timedelta(days=7)


def _load_json(path: Path):
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _load_jsonl(path: Path):
    rows = []
    if not path.exists():
        return rows
    decoder = json.JSONDecoder()
    text = path.read_text(encoding="utf-8")
    idx = 0
    n = len(text)
    while idx < n:
        # skip whitespace between records
        while idx < n and text[idx] in " \r\n\t":
            idx += 1
        if idx >= n:
            break
        try:
            obj, end = decoder.raw_decode(text, idx)
        except json.JSONDecodeError:
            # fall back to line-based parse for malformed trailing fragments
            line = text[idx:].splitlines()[0].strip()
            if not line:
                break
            obj = json.loads(line)
            end = idx + len(line)
        rows.append(obj)
        idx = end
    return rows


def _resolve_pseudonym(user_id: str, members_by_id: dict) -> str:
    """Map a Discord user_id to its pseudonymous handle.

    Resolved members use their display_name (public by design). Unresolved
    ids are mapped to a stable opaque token derived from a hash of the id,
    never the raw numeric id, so no Discord user id leaks into the export.
    """
    if not user_id:
        return "unknown_user"
    rec = members_by_id.get(user_id)
    if rec:
        return rec.get("display_name") or f"user_{_short_hash(user_id)}"
    return f"unknown_user_{_short_hash(user_id)}"


def _short_hash(value: str) -> str:
    return hashlib.sha1(value.encode("utf-8")).hexdigest()[:10]


def _normalize_message(rec: dict, members_by_id: dict, channels_by_id: dict) -> dict:
    author_id = rec.get("author_id") or ""
    channel_id = rec.get("channel_id") or ""
    return {
        "id": rec.get("message_id"),
        "user": _resolve_pseudonym(author_id, members_by_id),
        "message": _sanitize_content(rec.get("content")),
        "timestamp": rec.get("timestamp"),
        "channel": (channels_by_id.get(channel_id) or {}).get("name"),
        "mentions": [
            _resolve_pseudonym(uid, members_by_id)
            for uid in (rec.get("mention_user_ids") or [])
        ],
        "reply_to": rec.get("reply_to")
        or (rec.get("reference", {}) or {}).get("message_id"),
        "reactions": [
            r.get("emoji") if isinstance(r, dict) else r
            for r in (rec.get("reactions") or [])
        ],
    }


_MENTION_RE = re.compile(r"<@!?(\d+)>")


def _sanitize_content(text):
    """Strip raw Discord user IDs and probable secrets from message text.

    - ``<@ID>`` inline mentions leak numeric user IDs; replace with @user.
    - Probable API keys / tokens (sk-, sk-proj-, bearer, ghp_, etc.) must
      not enter the published artifact even if an author pasted them into
      the public Discord. Redact to a generic placeholder.
    """
    if not text:
        return text
    text = _MENTION_RE.sub("@user", text)
    return _SECRET_RE.sub("[REDACTED]", text)


_SECRET_RE = re.compile(
    r"""
    sk-[A-Za-z0-9]{20,} |          # openai / generic sk- keys
    sk-proj-[A-Za-z0-9_-]{20,} |    # openai project keys
    sk-pro\S{6,} |                 # user-redacted sk-pro fragments
    bearer\s+[A-Za-z0-9._-]{16,} |  # bearer tokens
    ghp_[A-Za-z0-9]{20,} |          # github pat
    xox[baprs]-[A-Za-z0-9-]{10,} |  # slack tokens
    AIza[0-9A-Za-z_-]{30,} |        # google api keys
    eyJ[A-Za-z0-9_-]{10,}\. |       # jwt
    (?<![A-Za-z0-9])[1-9A-HJ-NP-Za-km-z]{32,44}(?![A-Za-z0-9])  # crypto wallet addresses
    """,
    re.VERBOSE | re.IGNORECASE,
)


def _public_safe_message(norm: dict) -> dict:
    return {k: v for k, v in norm.items() if k != "message"}


def build_content_export(private_root: Path, out_root: Path) -> dict:
    private_root = Path(private_root)
    out_root = Path(out_root)

    members = _load_json(private_root / "data" / "raw" / "members_redacted.json") or []
    members_by_id = {m["user_id"]: m for m in members if "user_id" in m}
    channels = _load_json(private_root / "data" / "raw" / "channels.json") or []
    channels_by_id = {c["channel_id"]: c for c in channels if "channel_id" in c}

    messages_dir = private_root / "data" / "raw" / "messages"
    raw_messages = []
    for path in sorted(messages_dir.glob("*.jsonl")):
        raw_messages.extend(_load_jsonl(path))

    normalized = [
        _normalize_message(rec, members_by_id, channels_by_id) for rec in raw_messages
    ]
    # newest first
    normalized.sort(key=lambda m: m.get("timestamp") or "", reverse=True)

    now = datetime.now(timezone.utc)
    recent_24h = [m for m in normalized if _within(m.get("timestamp"), now, WINDOW_24H)]
    recent_7d = [m for m in normalized if _within(m.get("timestamp"), now, WINDOW_7D)]

    # private: full content (mirror of CA archive)
    priv_dir = private_root / "data" / "content"
    priv_dir.mkdir(parents=True, exist_ok=True)
    _write_json(priv_dir / "archive.json", _archive(normalized, "full"))
    _write_json(priv_dir / "recent_24h.json", _archive(recent_24h, "24h"))
    _write_json(priv_dir / "recent_7d.json", _archive(recent_7d, "7d"))

    # public repo: content-bearing export + public-safe fallback
    pub_dir = out_root / "data" / "public" / "content"
    pub_dir.mkdir(parents=True, exist_ok=True)
    _write_json(pub_dir / "archive.json", _archive(normalized, "full"))
    _write_json(pub_dir / "recent_24h.json", _archive(recent_24h, "24h"))
    _write_json(pub_dir / "recent_7d.json", _archive(recent_7d, "7d"))
    _write_json(
        pub_dir / "archive_public_safe.json",
        _archive([_public_safe_message(m) for m in normalized], "full_public_safe"),
    )

    return {
        "total_messages": len(normalized),
        "recent_24h": len(recent_24h),
        "recent_7d": len(recent_7d),
        "members_resolved": len(members_by_id),
        "channels_resolved": len(channels_by_id),
        "private_archive": str(priv_dir / "archive.json"),
        "public_archive": str(pub_dir / "archive.json"),
    }


def _within(ts: str | None, now: datetime, window: timedelta) -> bool:
    if not ts:
        return False
    try:
        dt = datetime.fromisoformat(ts)
    except ValueError:
        return False
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return now - dt <= window


def _archive(messages: list[dict], window: str) -> dict:
    return {
        "schema": "ori-discord-mirror-v1",
        "source": "open-research-institute-discord",
        "window": window,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "message_count": len(messages),
        "note": "Pseudonymous handles only; numeric user IDs excluded. Mirror of Defender CA archive shape (schema pending confirmation).",
        "message": messages,
    }


def _write_json(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
