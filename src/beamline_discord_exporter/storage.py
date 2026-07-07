from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from beamline_discord_exporter.models import (
    AttachmentRecord,
    ChannelRecord,
    ExportManifest,
    MemberRecord,
    MessageRecord,
    ReactionRecord,
    RoleRecord,
)


class ExportStore:
    """Append-only JSON/JSONL store for a permissioned Discord export."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.data_root = self.root / "data"
        self.raw_root = self.data_root / "raw"
        self.derived_root = self.data_root / "derived"
        self.messages_root = self.raw_root / "messages"
        self.threads_root = self.raw_root / "threads"
        self.attachments_root = self.raw_root / "attachments"

    def init(self) -> None:
        for path in [
            self.messages_root,
            self.threads_root,
            self.attachments_root,
            self.derived_root,
            self.root / "schemas",
            self.root / "docs",
        ]:
            path.mkdir(parents=True, exist_ok=True)

    def write_json(self, relative_path: str, payload: Any) -> Path:
        path = self.root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        return path

    def append_jsonl(self, relative_path: str, rows: Iterable[dict[str, Any]]) -> Path:
        path = self.root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, sort_keys=True, ensure_ascii=True) + "\n")
        return path

    def overwrite_jsonl(self, relative_path: str, rows: Iterable[dict[str, Any]]) -> Path:
        path = self.root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, sort_keys=True, ensure_ascii=True) + "\n")
        return path

    def read_jsonl(self, relative_path: str) -> list[dict[str, Any]]:
        path = self.root / relative_path
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().split("\n") if line.strip()]

    def write_manifest(self, manifest: ExportManifest) -> Path:
        return self.write_json("data/raw/guild.json", manifest.to_dict())

    def write_channels(self, channels: Iterable[ChannelRecord]) -> Path:
        return self.write_json("data/raw/channels.json", [item.to_dict() for item in channels])

    def write_roles(self, roles: Iterable[RoleRecord]) -> Path:
        return self.write_json("data/raw/roles.json", [item.to_dict() for item in roles])

    def write_members(self, members: Iterable[MemberRecord], *, redacted: bool = True) -> Path:
        suffix = "members_redacted.json" if redacted else "members.json"
        return self.write_json(f"data/raw/{suffix}", [item.to_dict() for item in members])

    def append_messages(self, channel_id: str, messages: Iterable[MessageRecord]) -> Path:
        return self.append_jsonl(
            f"data/raw/messages/{channel_id}.jsonl",
            (message.to_dict() for message in messages),
        )

    def append_thread_messages(self, thread_id: str, messages: Iterable[MessageRecord]) -> Path:
        return self.append_jsonl(
            f"data/raw/threads/{thread_id}.jsonl",
            (message.to_dict() for message in messages),
        )

    def append_reactions(self, reactions: Iterable[ReactionRecord]) -> Path:
        return self.append_jsonl(
            "data/raw/reactions.jsonl",
            (reaction.to_dict() for reaction in reactions),
        )

    def append_attachments(self, attachments: Iterable[AttachmentRecord]) -> Path:
        return self.append_jsonl(
            "data/raw/attachments_manifest.jsonl",
            (attachment.to_dict() for attachment in attachments),
        )

    def iter_message_rows(self) -> Iterable[dict[str, Any]]:
        for path in sorted(self.messages_root.glob("*.jsonl")):
            yield from self.read_jsonl(str(path.relative_to(self.root)))
        for path in sorted(self.threads_root.glob("*.jsonl")):
            yield from self.read_jsonl(str(path.relative_to(self.root)))
