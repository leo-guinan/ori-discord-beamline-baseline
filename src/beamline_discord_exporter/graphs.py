from __future__ import annotations

from collections import defaultdict
from itertools import combinations
from typing import Any

from beamline_discord_exporter.models import EdgeRecord


def _frame(message: dict[str, Any]) -> dict[str, Any]:
    return {
        "guild_id": message.get("guild_id"),
        "channel_id": message.get("channel_id"),
        "thread_id": message.get("thread_id"),
        "time_window": {
            "start": message.get("timestamp"),
            "end": message.get("timestamp"),
        },
        "observed_from": "discord_message_event",
    }


def build_direct_edges(messages: list[dict[str, Any]]) -> list[EdgeRecord]:
    """Build frame-preserving direct interaction edges from normalized messages."""
    edges: list[EdgeRecord] = []
    author_by_message = {row["message_id"]: row.get("author_id") for row in messages}

    for message in messages:
        source = message.get("author_id")
        if not source:
            continue

        reply_to = message.get("reply_to")
        reply_author = author_by_message.get(reply_to) if reply_to else None
        if reply_to and isinstance(reply_author, str) and reply_author != source:
            edges.append(
                EdgeRecord(
                    source_user_id=source,
                    target_user_id=reply_author,
                    edge_type="reply",
                    weight=1.0,
                    frame=_frame(message),
                    evidence=[message["message_id"], reply_to],
                )
            )

        for target in message.get("mention_user_ids", []):
            if target != source:
                edges.append(
                    EdgeRecord(
                        source_user_id=source,
                        target_user_id=target,
                        edge_type="mention",
                        weight=1.0,
                        frame=_frame(message),
                        evidence=[message["message_id"]],
                    )
                )

        for reaction in message.get("reactions", []):
            reactor = reaction.get("user_id")
            if reactor and reactor != source:
                edges.append(
                    EdgeRecord(
                        source_user_id=reactor,
                        target_user_id=source,
                        edge_type="reaction",
                        weight=1.0,
                        frame=_frame(message),
                        evidence=[message["message_id"]],
                    )
                )

    return edges


def build_indirect_edges(messages: list[dict[str, Any]], *, window_size: int = 25) -> list[EdgeRecord]:
    """Build conservative indirect co-presence edges.

    This is intentionally dumb: same channel/thread, same rolling window. Semantic continuation
    belongs in a later transform. The v0 artifact preserves the frame and evidence instead of
    pretending to know influence. A small mercy.
    """
    grouped: dict[tuple[str | None, str | None], list[dict[str, Any]]] = defaultdict(list)
    for message in sorted(messages, key=lambda row: row.get("timestamp") or ""):
        grouped[(message.get("channel_id"), message.get("thread_id"))].append(message)

    accumulator: dict[tuple[str, str, str, str | None, str | None], dict[str, Any]] = {}
    for (channel_id, thread_id), rows in grouped.items():
        for start in range(0, len(rows), window_size):
            window = rows[start : start + window_size]
            authors = sorted(str(row["author_id"]) for row in window if row.get("author_id"))
            if len(authors) < 2:
                continue
            evidence = [row["message_id"] for row in window]
            timestamps = [row.get("timestamp") for row in window if row.get("timestamp")]
            for a, b in combinations(authors, 2):
                first, second = sorted([a, b])
                key = (first, second, "co_presence", channel_id, thread_id)
                item = accumulator.setdefault(
                    key,
                    {
                        "source_user_id": key[0],
                        "target_user_id": key[1],
                        "edge_type": "co_presence",
                        "weight": 0.0,
                        "evidence": [],
                        "frame": {
                            "channel_id": channel_id,
                            "thread_id": thread_id,
                            "observed_from": "rolling_message_window",
                            "window_size": window_size,
                            "time_window": {"start": None, "end": None},
                        },
                    },
                )
                item["weight"] += 1.0
                item["evidence"].extend(evidence)
                if timestamps:
                    current = item["frame"]["time_window"]
                    current["start"] = min(filter(None, [current["start"], timestamps[0]])) if current["start"] else timestamps[0]
                    current["end"] = max(filter(None, [current["end"], timestamps[-1]])) if current["end"] else timestamps[-1]

    return [
        EdgeRecord(
            source_user_id=item["source_user_id"],
            target_user_id=item["target_user_id"],
            edge_type=item["edge_type"],
            weight=item["weight"],
            frame=item["frame"],
            evidence=sorted(set(item["evidence"])),
            transform="rolling_window_co_presence",
        )
        for item in accumulator.values()
    ]
