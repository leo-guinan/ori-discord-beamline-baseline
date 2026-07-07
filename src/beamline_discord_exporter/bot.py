from __future__ import annotations

import asyncio
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from beamline_discord_exporter.discord_adapter import (
    attachment_record,
    channel_record,
    member_record,
    message_record,
    reaction_record,
    role_record,
)
from beamline_discord_exporter.models import ExportManifest
from beamline_discord_exporter.storage import ExportStore


def _load_discord() -> Any:
    try:
        import discord
        from discord.ext import commands
    except ImportError as exc:  # pragma: no cover - exercised by CLI envs without deps
        raise RuntimeError("Install discord.py first: uv add discord.py") from exc
    return discord, commands


async def backfill_guild(*, token: str, guild_id: int, export_root: Path, limit_per_channel: int | None = None) -> None:
    discord, commands = _load_discord()
    intents = discord.Intents.default()
    intents.guilds = True
    intents.members = True
    intents.message_content = True
    bot = commands.Bot(command_prefix="!", intents=intents)
    store = ExportStore(export_root)
    store.init()

    @bot.event
    async def on_ready() -> None:  # type: ignore[no-untyped-def]
        guild = bot.get_guild(guild_id)
        if guild is None:
            await bot.close()
            raise RuntimeError(f"Bot cannot see guild {guild_id}")

        await export_topology(guild, store)
        for channel in guild.text_channels:
            await export_channel_history(channel, store, limit=limit_per_channel)
        for thread in guild.threads:
            await export_channel_history(thread, store, limit=limit_per_channel, is_thread=True)
        await bot.close()

    await bot.start(token)


async def microbatch_guild(*, token: str, guild_id: int, export_root: Path, limit_per_channel: int | None = None) -> int:
    discord, commands = _load_discord()
    intents = discord.Intents.default()
    intents.guilds = True
    intents.members = True
    intents.message_content = True
    bot = commands.Bot(command_prefix="!", intents=intents)
    store = ExportStore(export_root)
    store.init()
    new_messages = 0

    @bot.event
    async def on_ready() -> None:  # type: ignore[no-untyped-def]
        nonlocal new_messages
        guild = bot.get_guild(guild_id)
        if guild is None:
            await bot.close()
            raise RuntimeError(f"Bot cannot see guild {guild_id}")
        await export_topology(guild, store)
        for channel in guild.text_channels:
            after = latest_message_datetime(store, str(channel.id), is_thread=False)
            new_messages += await export_channel_history(channel, store, limit=limit_per_channel, after=after)
        for thread in guild.threads:
            after = latest_message_datetime(store, str(thread.id), is_thread=True)
            new_messages += await export_channel_history(thread, store, limit=limit_per_channel, is_thread=True, after=after)
        await bot.close()

    await bot.start(token)
    return new_messages


async def export_topology(guild: Any, store: ExportStore) -> None:
    guild_id = str(guild.id)
    store.write_manifest(ExportManifest(guild_id=guild_id, guild_name=getattr(guild, "name", None)))
    channels = [channel_record(channel, guild_id) for channel in guild.channels]
    store.write_channels(channels)
    store.write_roles(role_record(role, guild_id) for role in guild.roles)
    try:
        members = [member_record(member, guild_id) async for member in guild.fetch_members(limit=None)]
    except Exception:
        members = [member_record(member, guild_id) for member in getattr(guild, "members", [])]
    store.write_members(members, redacted=True)


async def export_channel_history(
    channel: Any,
    store: ExportStore,
    *,
    limit: int | None,
    is_thread: bool = False,
    after: datetime | None = None,
) -> int:
    records = []
    reactions = []
    attachments = []
    try:
        async for message in channel.history(limit=limit, oldest_first=True, after=after):
            record = message_record(message)
            records.append(record)
            reactions.extend(reaction_record(reaction, message) for reaction in getattr(message, "reactions", []))
            attachments.extend(attachment_record(item, str(message.id)) for item in getattr(message, "attachments", []))
    except Exception as exc:
        print(f"skip channel {getattr(channel, 'id', '?')}: {exc}")
        return 0

    if is_thread:
        store.append_thread_messages(str(channel.id), records)
    else:
        store.append_messages(str(channel.id), records)
    store.append_reactions(reactions)
    store.append_attachments(attachments)
    return len(records)


def latest_message_datetime(store: ExportStore, channel_id: str, *, is_thread: bool) -> datetime | None:
    relative = f"data/raw/{'threads' if is_thread else 'messages'}/{channel_id}.jsonl"
    latest = None
    for row in store.read_jsonl(relative):
        value = row.get("timestamp")
        if not value:
            continue
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            continue
        latest = parsed if latest is None or parsed > latest else latest
    return latest


class LiveRecorder:
    def __init__(self, export_root: Path) -> None:
        self.store = ExportStore(export_root)
        self.store.init()

    async def on_message(self, message: Any) -> None:
        if getattr(getattr(message, "author", None), "bot", False):
            return
        record = message_record(message)
        if record.thread_id:
            self.store.append_thread_messages(record.thread_id, [record])
        else:
            self.store.append_messages(record.channel_id, [record])


def run_live_bot(export_root: Path, *, token: str | None = None, prefix: str = "!beamline") -> None:
    discord, commands = _load_discord()
    intents = discord.Intents.default()
    intents.guilds = True
    intents.members = True
    intents.message_content = True
    intents.reactions = True
    bot = commands.Bot(command_prefix=prefix, intents=intents)
    recorder = LiveRecorder(export_root)

    @bot.event
    async def on_ready() -> None:  # type: ignore[no-untyped-def]
        print(f"beamline discord exporter ready as {bot.user}")

    @bot.event
    async def on_message(message: Any) -> None:
        await recorder.on_message(message)
        await bot.process_commands(message)

    @bot.command(name="backfill")
    @commands.has_permissions(manage_guild=True)
    async def backfill(ctx: Any, limit: int | None = None) -> None:
        await ctx.reply("Backfill started. This may take a while; Discord rate limits are not impressed by your ontology.")
        await export_topology(ctx.guild, recorder.store)
        for channel in ctx.guild.text_channels:
            await export_channel_history(channel, recorder.store, limit=limit)
        await ctx.reply("Backfill complete. Raw ledger updated locally.")

    bot.run(token or os.environ["DISCORD_TOKEN"])


def run_backfill_from_env(export_root: Path, *, guild_id: int, limit_per_channel: int | None = None) -> None:
    asyncio.run(
        backfill_guild(
            token=os.environ["DISCORD_TOKEN"],
            guild_id=guild_id,
            export_root=export_root,
            limit_per_channel=limit_per_channel,
        )
    )


def run_microbatch_from_env(export_root: Path, *, guild_id: int, limit_per_channel: int | None = None) -> int:
    return asyncio.run(
        microbatch_guild(
            token=os.environ["DISCORD_TOKEN"],
            guild_id=guild_id,
            export_root=export_root,
            limit_per_channel=limit_per_channel,
        )
    )
