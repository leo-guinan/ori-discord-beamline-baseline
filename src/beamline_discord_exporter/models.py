from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any


def iso_now() -> str:
    return datetime.now(UTC).isoformat()


def clean_dict(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: clean_dict(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [clean_dict(v) for v in value]
    return value


@dataclass(frozen=True)
class ExportManifest:
    guild_id: str
    guild_name: str | None
    exported_at: str = field(default_factory=iso_now)
    exporter_version: str = "0.1.0"
    scope: str = "permissioned_bot_visible_surface"
    privacy_boundary: str = "raw Discord content stays local unless the operator explicitly publishes it"

    def to_dict(self) -> dict[str, Any]:
        return clean_dict(asdict(self))


@dataclass(frozen=True)
class ChannelRecord:
    channel_id: str
    guild_id: str
    name: str | None
    type: str
    parent_id: str | None = None
    position: int | None = None
    topic: str | None = None
    archived: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        return clean_dict(asdict(self))


@dataclass(frozen=True)
class RoleRecord:
    role_id: str
    guild_id: str
    name: str
    position: int | None = None
    permissions: str | None = None
    color: int | None = None
    hoist: bool | None = None
    mentionable: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        return clean_dict(asdict(self))


@dataclass(frozen=True)
class MemberRecord:
    user_id: str
    guild_id: str
    display_name: str | None = None
    bot: bool | None = None
    joined_at: str | None = None
    role_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return clean_dict(asdict(self))


@dataclass(frozen=True)
class AttachmentRecord:
    attachment_id: str
    message_id: str
    filename: str | None = None
    url: str | None = None
    proxy_url: str | None = None
    content_type: str | None = None
    size: int | None = None
    width: int | None = None
    height: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return clean_dict(asdict(self))


@dataclass(frozen=True)
class ReactionRecord:
    message_id: str
    channel_id: str
    emoji: str
    count: int
    user_id: str | None = None
    observed_at: str = field(default_factory=iso_now)

    def to_dict(self) -> dict[str, Any]:
        return clean_dict(asdict(self))


@dataclass(frozen=True)
class MessageRecord:
    message_id: str
    guild_id: str | None
    channel_id: str
    thread_id: str | None
    author_id: str
    timestamp: str
    edited_timestamp: str | None = None
    content: str | None = None
    reply_to: str | None = None
    mention_user_ids: list[str] = field(default_factory=list)
    mention_role_ids: list[str] = field(default_factory=list)
    attachment_ids: list[str] = field(default_factory=list)
    attachments: list[dict[str, Any]] = field(default_factory=list)
    embeds: list[dict[str, Any]] = field(default_factory=list)
    reactions: list[dict[str, Any]] = field(default_factory=list)
    jump_url: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return clean_dict(asdict(self))


@dataclass(frozen=True)
class EdgeRecord:
    source_user_id: str
    target_user_id: str
    edge_type: str
    weight: float
    frame: dict[str, Any]
    evidence: list[str] = field(default_factory=list)
    transform: str = "direct_event"

    def to_dict(self) -> dict[str, Any]:
        return clean_dict(asdict(self))
