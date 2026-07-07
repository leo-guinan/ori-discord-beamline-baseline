from __future__ import annotations

from typing import Any

from beamline_discord_exporter.models import (
    AttachmentRecord,
    ChannelRecord,
    MemberRecord,
    MessageRecord,
    ReactionRecord,
    RoleRecord,
)


def _snowflake(value: Any) -> str | None:
    if value is None:
        return None
    return str(getattr(value, "id", value))


def _iso(value: Any) -> str | None:
    return value.isoformat() if value else None


def channel_record(channel: Any, guild_id: str) -> ChannelRecord:
    return ChannelRecord(
        channel_id=str(channel.id),
        guild_id=guild_id,
        name=getattr(channel, "name", None),
        type=channel.__class__.__name__,
        parent_id=_snowflake(getattr(channel, "parent", None)),
        position=getattr(channel, "position", None),
        topic=getattr(channel, "topic", None),
        archived=getattr(getattr(channel, "thread_metadata", None), "archived", None),
    )


def role_record(role: Any, guild_id: str) -> RoleRecord:
    permissions = getattr(role, "permissions", None)
    return RoleRecord(
        role_id=str(role.id),
        guild_id=guild_id,
        name=getattr(role, "name", ""),
        position=getattr(role, "position", None),
        permissions=str(getattr(permissions, "value", permissions)) if permissions is not None else None,
        color=getattr(getattr(role, "color", None), "value", None),
        hoist=getattr(role, "hoist", None),
        mentionable=getattr(role, "mentionable", None),
    )


def member_record(member: Any, guild_id: str) -> MemberRecord:
    return MemberRecord(
        user_id=str(member.id),
        guild_id=guild_id,
        display_name=getattr(member, "display_name", None),
        bot=getattr(member, "bot", None),
        joined_at=_iso(getattr(member, "joined_at", None)),
        role_ids=[str(role.id) for role in getattr(member, "roles", []) if getattr(role, "id", None)],
    )


def attachment_record(attachment: Any, message_id: str) -> AttachmentRecord:
    return AttachmentRecord(
        attachment_id=str(attachment.id),
        message_id=message_id,
        filename=getattr(attachment, "filename", None),
        url=getattr(attachment, "url", None),
        proxy_url=getattr(attachment, "proxy_url", None),
        content_type=getattr(attachment, "content_type", None),
        size=getattr(attachment, "size", None),
        width=getattr(attachment, "width", None),
        height=getattr(attachment, "height", None),
    )


def reaction_record(reaction: Any, message: Any) -> ReactionRecord:
    return ReactionRecord(
        message_id=str(message.id),
        channel_id=str(message.channel.id),
        emoji=str(getattr(reaction, "emoji", reaction)),
        count=int(getattr(reaction, "count", 1)),
    )


def message_record(message: Any) -> MessageRecord:
    reference = getattr(message, "reference", None)
    guild = getattr(message, "guild", None)
    channel = getattr(message, "channel", None)
    channel_id = _snowflake(channel) or "unknown-channel"
    thread_id = channel_id if channel and channel.__class__.__name__ == "Thread" else None
    attachments = [attachment_record(item, str(message.id)).to_dict() for item in getattr(message, "attachments", [])]
    reactions = [
        {"emoji": str(getattr(item, "emoji", item)), "count": int(getattr(item, "count", 1))}
        for item in getattr(message, "reactions", [])
    ]
    embeds = []
    for embed in getattr(message, "embeds", []):
        to_dict = getattr(embed, "to_dict", None)
        embeds.append(to_dict() if callable(to_dict) else {"repr": repr(embed)})

    return MessageRecord(
        message_id=str(message.id),
        guild_id=_snowflake(guild),
        channel_id=channel_id,
        thread_id=thread_id,
        author_id=str(message.author.id),
        timestamp=_iso(getattr(message, "created_at", None)) or "",
        edited_timestamp=_iso(getattr(message, "edited_at", None)),
        content=getattr(message, "content", None),
        reply_to=_snowflake(getattr(reference, "message_id", None)),
        mention_user_ids=[str(user.id) for user in getattr(message, "mentions", [])],
        mention_role_ids=[str(role.id) for role in getattr(message, "role_mentions", [])],
        attachment_ids=[item["attachment_id"] for item in attachments],
        attachments=attachments,
        embeds=embeds,
        reactions=reactions,
        jump_url=getattr(message, "jump_url", None),
    )
