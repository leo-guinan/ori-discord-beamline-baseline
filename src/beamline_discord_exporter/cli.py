from __future__ import annotations

import argparse
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path

from beamline_discord_exporter.bot import run_backfill_from_env, run_live_bot, run_microbatch_from_env
from beamline_discord_exporter.github_sync import sync_to_git
from beamline_discord_exporter.graphs import build_direct_edges, build_indirect_edges
from beamline_discord_exporter.models import ChannelRecord, ExportManifest, MemberRecord, MessageRecord, RoleRecord
from beamline_discord_exporter.public_graph import build_public_graph
from beamline_discord_exporter.content_export import build_content_export
from beamline_discord_exporter.storage import ExportStore
from beamline_discord_exporter.surprisal import build_receiver_surprisal_audit

README = """# Beamline Discord Export

Permissioned Discord-to-GitHub event ledger for reproducible Beamline network analysis.

This repository is an export surface, not consent theater. The bot only records channels it can see and operators should publish only after the server agrees on scope.

Core paths:

- `data/raw/`: append-only Discord topology and message JSON/JSONL
- `data/derived/`: reproducible graph transforms
- `schemas/`: event and graph contracts

Run locally:

```bash
beamline-discord init --root .
DISCORD_TOKEN=... beamline-discord backfill --guild-id 123 --root .
beamline-discord build-graphs --root .
beamline-discord sync --root .          # local git commit only
beamline-discord sync --root . --push   # explicit external publication
```
"""

CONSENT = """# Consent Boundary

This exporter is for communities that explicitly agree to shared analysis.

Minimum operating rules:

1. Announce the bot and export scope before collection.
2. Export only channels the bot is permissioned to see.
3. Treat raw message content as sensitive by default.
4. Publish to GitHub only after the server agrees to the public/private boundary.
5. Preserve evidence pointers so derived claims can be audited or contested.
"""

EXPORT_SCOPE = """# Export Scope

Captured in v0:

- Guild metadata
- Channels/categories/threads visible to the bot
- Roles and redacted member records
- Message events: author, timestamps, content if Message Content intent is enabled, replies, mentions, attachments, embeds, reactions
- Derived direct edges: replies, mentions, reactions with evidence message IDs
- Derived indirect edges: rolling-window co-presence with explicit frame

Not captured in v0:

- Deleted historical messages before bot installation
- Private channels the bot cannot see
- Voice event streams
- Full reaction user lists during backfill unless Discord exposes/fetches them in a later adapter
- Claims of semantic influence. v0 records evidence; it does not pretend to read minds.
"""

MESSAGE_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Beamline Discord message event",
    "type": "object",
    "required": ["message_id", "channel_id", "author_id", "timestamp"],
    "properties": {
        "message_id": {"type": "string"},
        "guild_id": {"type": ["string", "null"]},
        "channel_id": {"type": "string"},
        "thread_id": {"type": ["string", "null"]},
        "author_id": {"type": "string"},
        "timestamp": {"type": "string"},
        "edited_timestamp": {"type": ["string", "null"]},
        "content": {"type": ["string", "null"]},
        "reply_to": {"type": ["string", "null"]},
        "mention_user_ids": {"type": "array", "items": {"type": "string"}},
        "mention_role_ids": {"type": "array", "items": {"type": "string"}},
        "attachments": {"type": "array"},
        "embeds": {"type": "array"},
        "reactions": {"type": "array"},
    },
}

EDGE_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Beamline graph edge",
    "type": "object",
    "required": ["source_user_id", "target_user_id", "edge_type", "weight", "frame", "evidence", "transform"],
    "properties": {
        "source_user_id": {"type": "string"},
        "target_user_id": {"type": "string"},
        "edge_type": {"type": "string"},
        "weight": {"type": "number"},
        "frame": {"type": "object"},
        "evidence": {"type": "array", "items": {"type": "string"}},
        "transform": {"type": "string"},
    },
}


def init_repo(root: Path) -> None:
    store = ExportStore(root)
    store.init()
    (root / "README.md").write_text(README)
    (root / "CONSENT.md").write_text(CONSENT)
    (root / "EXPORT_SCOPE.md").write_text(EXPORT_SCOPE)
    store.write_json("schemas/message_event.schema.json", MESSAGE_SCHEMA)
    store.write_json("schemas/graph_edge.schema.json", EDGE_SCHEMA)


def export_fixture(root: Path) -> None:
    init_repo(root)
    store = ExportStore(root)
    store.write_manifest(ExportManifest(guild_id="fixture-guild", guild_name="Fixture Guild"))
    store.write_channels([
        ChannelRecord(channel_id="c-general", guild_id="fixture-guild", name="general", type="TextChannel"),
        ChannelRecord(channel_id="c-research", guild_id="fixture-guild", name="research", type="TextChannel"),
    ])
    store.write_roles([RoleRecord(role_id="r-researcher", guild_id="fixture-guild", name="researcher")])
    store.write_members([
        MemberRecord(user_id="alice", guild_id="fixture-guild", display_name="alice", role_ids=["r-researcher"]),
        MemberRecord(user_id="bob", guild_id="fixture-guild", display_name="bob", role_ids=["r-researcher"]),
        MemberRecord(user_id="carol", guild_id="fixture-guild", display_name="carol", role_ids=[]),
    ])
    base = datetime(2026, 7, 6, tzinfo=UTC)
    messages = [
        MessageRecord(
            message_id="m1",
            guild_id="fixture-guild",
            channel_id="c-general",
            thread_id=None,
            author_id="alice",
            timestamp=base.isoformat(),
            content="The server is a moving field, not a pile of chat logs.",
            mention_user_ids=["bob"],
        ),
        MessageRecord(
            message_id="m2",
            guild_id="fixture-guild",
            channel_id="c-general",
            thread_id=None,
            author_id="bob",
            timestamp=(base + timedelta(minutes=3)).isoformat(),
            content="Agree. The frame matters.",
            reply_to="m1",
            reactions=[{"emoji": "🛰️", "count": 1, "user_id": "carol"}],
        ),
        MessageRecord(
            message_id="m3",
            guild_id="fixture-guild",
            channel_id="c-general",
            thread_id=None,
            author_id="carol",
            timestamp=(base + timedelta(minutes=8)).isoformat(),
            content="Can we publish the ledger and keep raw consent visible?",
        ),
    ]
    store.append_messages("c-general", messages)


def build_graphs(root: Path, *, window_size: int) -> dict[str, int]:
    store = ExportStore(root)
    messages = list(store.iter_message_rows())
    direct = build_direct_edges(messages)
    indirect = build_indirect_edges(messages, window_size=window_size)
    store.overwrite_jsonl("data/derived/direct_edges.jsonl", (edge.to_dict() for edge in direct))
    store.overwrite_jsonl("data/derived/indirect_edges.jsonl", (edge.to_dict() for edge in indirect))
    return {"messages": len(messages), "direct_edges": len(direct), "indirect_edges": len(indirect)}


def build_surprisal(
    root: Path,
    *,
    gap_minutes: int,
    recent_participants: int,
    top_k: int,
    min_receiver_corpus_units: int = 20,
    max_daily_events_per_sender_receiver: int = 5,
    novelty_percentile: float = 95.0,
    min_receiver_threshold_scores: int = 20,
    calibration_days: int = 42,
) -> dict[str, int]:
    store = ExportStore(root)
    messages = list(store.iter_message_rows())
    units, records, audit = build_receiver_surprisal_audit(
        messages,
        gap_minutes=gap_minutes,
        recent_participants=recent_participants,
        top_k=top_k,
        min_receiver_corpus_units=min_receiver_corpus_units,
        max_daily_events_per_sender_receiver=max_daily_events_per_sender_receiver,
        novelty_percentile=novelty_percentile,
        min_receiver_threshold_scores=min_receiver_threshold_scores,
        calibration_days=calibration_days,
    )
    store.overwrite_jsonl("data/derived/transmission_units.jsonl", (unit.to_dict() for unit in units))
    store.overwrite_jsonl("data/derived/receiver_surprisal_v1.jsonl", (record.to_dict() for record in records))
    store.overwrite_jsonl("data/derived/receiver_surprisal_audit.jsonl", audit)
    return {"messages": len(messages), "transmission_units": len(units), "receiver_surprisal_pairs": len(records), "receiver_surprisal_audit_rows": len(audit)}


def run_microbatch(
    root: Path,
    *,
    guild_id: int,
    gap_minutes: int,
    recent_participants: int,
    top_k: int,
    min_receiver_corpus_units: int = 20,
    max_daily_events_per_sender_receiver: int = 5,
    novelty_percentile: float = 95.0,
    min_receiver_threshold_scores: int = 20,
    calibration_days: int = 42,
) -> dict[str, int]:
    new_messages = run_microbatch_from_env(root, guild_id=guild_id)
    graph_counts = build_graphs(root, window_size=25)
    surprisal_counts = build_surprisal(
        root,
        gap_minutes=gap_minutes,
        recent_participants=recent_participants,
        top_k=top_k,
        min_receiver_corpus_units=min_receiver_corpus_units,
        max_daily_events_per_sender_receiver=max_daily_events_per_sender_receiver,
        novelty_percentile=novelty_percentile,
        min_receiver_threshold_scores=min_receiver_threshold_scores,
        calibration_days=calibration_days,
    )
    return {"new_messages": new_messages, **graph_counts, **surprisal_counts}


def build_weekly_review(root: Path, *, sample_size: int = 20, seed: int = 17) -> dict[str, int]:
    store = ExportStore(root)
    audit = store.read_jsonl("data/derived/receiver_surprisal_audit.jsonl")
    accepted = [row for row in audit if row.get("decision") == "accepted"]
    rejected = [row for row in audit if row.get("decision") == "rejected"]
    scored = [row for row in audit if row.get("surprisal_v1") is not None and row.get("theta_novel") is not None]
    highest = sorted(accepted, key=lambda row: row.get("surprisal_v1") or 0.0, reverse=True)[:sample_size]
    borderline = sorted(scored, key=lambda row: abs((row.get("surprisal_v1") or 0.0) - (row.get("theta_novel") or 0.0)))[:sample_size]
    rejected_sample = rejected[:]
    random.Random(seed).shuffle(rejected_sample)
    rejected_sample = rejected_sample[:sample_size]
    store.write_json(
        "data/review/weekly_surprisal_review.json",
        {
            "generated_at": datetime.now(UTC).isoformat(),
            "artifact": "weekly_stratified_surprisal_review",
            "protocol": "Hand-label highest scores, borderline cases, and random rejected pairs. Estimate false negatives before enabling personal mirror or interventions.",
            "target_dropped_signal_precision": 0.80,
            "samples": {"highest_scores": highest, "borderline": borderline, "random_rejected": rejected_sample},
        },
    )
    return {"audit_rows": len(audit), "highest_scores": len(highest), "borderline": len(borderline), "random_rejected": len(rejected_sample)}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Permissioned Discord-to-Beamline exporter")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ["init", "fixture"]:
        item = sub.add_parser(name)
        item.add_argument("--root", type=Path, default=Path("discord-beamline-export"))
    graphs = sub.add_parser("build-graphs")
    graphs.add_argument("--root", type=Path, default=Path("discord-beamline-export"))
    graphs.add_argument("--window-size", type=int, default=25)
    surprisal = sub.add_parser("build-surprisal")
    surprisal.add_argument("--root", type=Path, default=Path("discord-beamline-export"))
    surprisal.add_argument("--gap-minutes", type=int, default=10)
    surprisal.add_argument("--recent-participants", type=int, default=3)
    surprisal.add_argument("--top-k", type=int, default=5)
    surprisal.add_argument("--min-receiver-corpus-units", type=int, default=20)
    surprisal.add_argument("--max-daily-events-per-sender-receiver", type=int, default=5)
    surprisal.add_argument("--novelty-percentile", type=float, default=95.0)
    surprisal.add_argument("--min-receiver-threshold-scores", type=int, default=20)
    surprisal.add_argument("--calibration-days", type=int, default=42)
    backfill = sub.add_parser("backfill")
    backfill.add_argument("--root", type=Path, default=Path("discord-beamline-export"))
    backfill.add_argument("--guild-id", type=int, required=True)
    backfill.add_argument("--limit-per-channel", type=int, default=None)
    microbatch = sub.add_parser("microbatch")
    microbatch.add_argument("--root", type=Path, default=Path("discord-beamline-export"))
    microbatch.add_argument("--guild-id", type=int, required=True)
    microbatch.add_argument("--gap-minutes", type=int, default=10)
    microbatch.add_argument("--recent-participants", type=int, default=3)
    microbatch.add_argument("--top-k", type=int, default=5)
    microbatch.add_argument("--min-receiver-corpus-units", type=int, default=20)
    microbatch.add_argument("--max-daily-events-per-sender-receiver", type=int, default=5)
    microbatch.add_argument("--novelty-percentile", type=float, default=95.0)
    microbatch.add_argument("--min-receiver-threshold-scores", type=int, default=20)
    microbatch.add_argument("--calibration-days", type=int, default=42)
    review = sub.add_parser("weekly-review")
    review.add_argument("--root", type=Path, default=Path("discord-beamline-export"))
    review.add_argument("--sample-size", type=int, default=20)
    review.add_argument("--seed", type=int, default=17)
    live = sub.add_parser("live")
    live.add_argument("--root", type=Path, default=Path("discord-beamline-export"))
    live.add_argument("--prefix", default="!beamline")
    sync = sub.add_parser("sync")
    sync.add_argument("--root", type=Path, default=Path("discord-beamline-export"))
    sync.add_argument("--message", default="Update Discord Beamline export")
    sync.add_argument("--push", action="store_true")
    sync.add_argument(
        "--private-root",
        type=Path,
        default=None,
        help="optional private export tree; if given, the public-safe interaction graph is regenerated before sync",
    )
    pubgraph = sub.add_parser("build-public-graph")
    pubgraph.add_argument("--private-root", type=Path, required=True, help="private export tree with data/derived/direct_edges.jsonl")
    pubgraph.add_argument("--out", type=Path, default=Path("."), help="public repo root to write data/public + docs into")
    pubgraph.add_argument("--top-n", type=int, default=80)
    pubgraph.add_argument("--seed", type=int, default=17)
    content = sub.add_parser("export-content")
    content.add_argument("--root", type=Path, required=True, help="private export tree with data/raw/{messages,members_redacted,channels}.json")
    content.add_argument("--out", type=Path, default=Path("."), help="public repo root to write data/public/content into")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    if args.command == "init":
        init_repo(args.root)
        print(f"initialized {args.root}")
    elif args.command == "fixture":
        export_fixture(args.root)
        print(f"wrote synthetic fixture to {args.root}")
    elif args.command == "build-graphs":
        counts = build_graphs(args.root, window_size=args.window_size)
        print(counts)
    elif args.command == "build-surprisal":
        counts = build_surprisal(
            args.root,
            gap_minutes=args.gap_minutes,
            recent_participants=args.recent_participants,
            top_k=args.top_k,
            min_receiver_corpus_units=args.min_receiver_corpus_units,
            max_daily_events_per_sender_receiver=args.max_daily_events_per_sender_receiver,
            novelty_percentile=args.novelty_percentile,
            min_receiver_threshold_scores=args.min_receiver_threshold_scores,
            calibration_days=args.calibration_days,
        )
        print(counts)
    elif args.command == "backfill":
        run_backfill_from_env(args.root, guild_id=args.guild_id, limit_per_channel=args.limit_per_channel)
    elif args.command == "microbatch":
        counts = run_microbatch(
            args.root,
            guild_id=args.guild_id,
            gap_minutes=args.gap_minutes,
            recent_participants=args.recent_participants,
            top_k=args.top_k,
            min_receiver_corpus_units=args.min_receiver_corpus_units,
            max_daily_events_per_sender_receiver=args.max_daily_events_per_sender_receiver,
            novelty_percentile=args.novelty_percentile,
            min_receiver_threshold_scores=args.min_receiver_threshold_scores,
            calibration_days=args.calibration_days,
        )
        print(counts)
    elif args.command == "weekly-review":
        counts = build_weekly_review(args.root, sample_size=args.sample_size, seed=args.seed)
        print(counts)
    elif args.command == "live":
        run_live_bot(args.root, prefix=args.prefix)
    elif args.command == "build-public-graph":
        result = build_public_graph(
            args.private_root,
            args.out,
            top_n=args.top_n,
            seed=args.seed,
        )
        print(result)
    elif args.command == "export-content":
        result = build_content_export(args.root, args.out)
        print(result)
    elif args.command == "sync":
        # Keep the public-safe interaction graph and the normalized content
        # export current on every publish, if a private export tree is supplied.
        if args.private_root is not None:
            private_edges = Path(args.private_root) / "data" / "derived" / "direct_edges.jsonl"
            if private_edges.exists():
                built = build_public_graph(args.private_root, args.root)
                print("public graph:", built)
            else:
                print("public graph skipped: no derived direct edges at", private_edges)
            content = build_content_export(args.private_root, args.root)
            print("content export:", content)
        result = sync_to_git(args.root, message=args.message, push=args.push)
        print(result)


if __name__ == "__main__":
    main()
