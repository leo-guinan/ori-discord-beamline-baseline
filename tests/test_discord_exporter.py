import json
from pathlib import Path

from beamline_discord_exporter.cli import build_graphs, build_surprisal, build_weekly_review, export_fixture, init_repo
from beamline_discord_exporter.content_export import build_content_export
from beamline_discord_exporter.graphs import build_direct_edges, build_indirect_edges
from beamline_discord_exporter.storage import ExportStore
from beamline_discord_exporter.surprisal import build_receiver_surprisal, build_receiver_surprisal_audit, build_transmission_units


def test_fixture_export_builds_graphs(tmp_path: Path) -> None:
    export_fixture(tmp_path)
    counts = build_graphs(tmp_path, window_size=10)

    assert counts == {"messages": 3, "direct_edges": 3, "indirect_edges": 3}
    direct = (tmp_path / "data" / "derived" / "direct_edges.jsonl").read_text().splitlines()
    indirect = (tmp_path / "data" / "derived" / "indirect_edges.jsonl").read_text().splitlines()
    assert {json.loads(line)["edge_type"] for line in direct} == {"mention", "reply", "reaction"}
    assert {json.loads(line)["edge_type"] for line in indirect} == {"co_presence"}


def test_graphs_preserve_frame_and_evidence() -> None:
    messages = [
        {
            "message_id": "m1",
            "guild_id": "g1",
            "channel_id": "c1",
            "thread_id": None,
            "author_id": "alice",
            "timestamp": "2026-07-06T00:00:00+00:00",
            "mention_user_ids": ["bob"],
        },
        {
            "message_id": "m2",
            "guild_id": "g1",
            "channel_id": "c1",
            "thread_id": None,
            "author_id": "bob",
            "timestamp": "2026-07-06T00:01:00+00:00",
            "reply_to": "m1",
            "mention_user_ids": [],
        },
    ]

    direct = build_direct_edges(messages)
    indirect = build_indirect_edges(messages, window_size=2)

    assert len(direct) == 2
    assert direct[0].frame["observed_from"] == "discord_message_event"
    assert direct[0].evidence
    assert len(indirect) == 1
    assert indirect[0].transform == "rolling_window_co_presence"
    assert indirect[0].frame["time_window"]["start"] == "2026-07-06T00:00:00+00:00"


def test_init_writes_public_contract(tmp_path: Path) -> None:
    init_repo(tmp_path)
    store = ExportStore(tmp_path)

    assert (tmp_path / "CONSENT.md").exists()
    assert (tmp_path / "EXPORT_SCOPE.md").exists()
    assert store.read_jsonl("data/raw/messages/missing.jsonl") == []
    schema = json.loads((tmp_path / "schemas" / "message_event.schema.json").read_text())
    assert schema["required"] == ["message_id", "channel_id", "author_id", "timestamp"]


def test_jsonl_reader_survives_unicode_line_separator(tmp_path: Path) -> None:
    store = ExportStore(tmp_path)
    store.init()
    row = {
        "message_id": "m-line-separator",
        "channel_id": "c1",
        "author_id": "alice",
        "timestamp": "2026-07-06T00:00:00+00:00",
        "content": "before\u2028after",
    }

    store.append_jsonl("data/raw/messages/c1.jsonl", [row])

    assert store.read_jsonl("data/raw/messages/c1.jsonl") == [row]


def test_transmission_units_group_consecutive_same_author_messages() -> None:
    messages = [
        {"message_id": "m1", "guild_id": "g", "channel_id": "c", "thread_id": None, "author_id": "alice", "timestamp": "2026-07-06T00:00:00+00:00", "content": "first part"},
        {"message_id": "m2", "guild_id": "g", "channel_id": "c", "thread_id": None, "author_id": "alice", "timestamp": "2026-07-06T00:04:00+00:00", "content": "second part"},
        {"message_id": "m3", "guild_id": "g", "channel_id": "c", "thread_id": None, "author_id": "bob", "timestamp": "2026-07-06T00:05:00+00:00", "content": "reply"},
    ]

    units = build_transmission_units(messages, gap_minutes=10)

    assert len(units) == 2
    assert units[0].message_ids == ["m1", "m2"]
    assert "first part\nsecond part" == units[0].text


def test_receiver_surprisal_uses_indexed_candidates_not_everyone() -> None:
    messages = [
        {"message_id": "a1", "guild_id": "g", "channel_id": "c", "thread_id": None, "author_id": "alice", "timestamp": "2026-07-06T00:00:00+00:00", "content": "quaternion beamline frame evidence"},
        {"message_id": "b1", "guild_id": "g", "channel_id": "c", "thread_id": None, "author_id": "bob", "timestamp": "2026-07-06T00:01:00+00:00", "content": "server export consent ledger"},
        {"message_id": "c1", "guild_id": "g", "channel_id": "c", "thread_id": None, "author_id": "carol", "timestamp": "2026-07-06T00:02:00+00:00", "content": "unrelated corpus"},
        {"message_id": "a2", "guild_id": "g", "channel_id": "c", "thread_id": None, "author_id": "alice", "timestamp": "2026-07-06T00:03:00+00:00", "content": "hey bob new semantic velocity claim", "mention_user_ids": ["bob"]},
    ]

    units, records = build_receiver_surprisal(
        messages,
        recent_participants=2,
        top_k=2,
        min_receiver_corpus_units=1,
        min_receiver_threshold_scores=0,
        calibration_days=0,
    )

    assert len(units) == 4
    by_unit = {}
    for record in records:
        by_unit.setdefault(record.unit_id, []).append(record)
    assert all(len(unit_records) <= 2 for unit_records in by_unit.values())
    mention_records = [record for record in records if record.candidate_reason == "mention"]
    assert [record.receiver_user_id for record in mention_records] == ["bob"]
    assert 0.0 <= mention_records[0].surprisal_v1 <= 1.0
    assert mention_records[0].receiver_corpus_units == 1
    assert mention_records[0].frame["direction"] == "sender_to_receiver"
    assert mention_records[0].concept_ids


def test_receiver_surprisal_suppresses_thin_receiver_corpus() -> None:
    messages = [
        {"message_id": "b1", "guild_id": "g", "channel_id": "c", "thread_id": None, "author_id": "bob", "timestamp": "2026-07-06T00:00:00+00:00", "content": "seed corpus"},
        {"message_id": "a1", "guild_id": "g", "channel_id": "c", "thread_id": None, "author_id": "alice", "timestamp": "2026-07-06T00:01:00+00:00", "content": "hey bob new claim", "mention_user_ids": ["bob"]},
    ]

    _units, records = build_receiver_surprisal(messages, min_receiver_corpus_units=20)

    assert records == []


def test_receiver_surprisal_audit_logs_rejected_pairs() -> None:
    messages = [
        {"message_id": "b1", "guild_id": "g", "channel_id": "c", "thread_id": None, "author_id": "bob", "timestamp": "2026-07-06T00:00:00+00:00", "content": "seed corpus"},
        {"message_id": "a1", "guild_id": "g", "channel_id": "c", "thread_id": None, "author_id": "alice", "timestamp": "2026-07-06T00:01:00+00:00", "content": "hey bob new claim", "mention_user_ids": ["bob"]},
    ]

    _units, records, audit = build_receiver_surprisal_audit(messages, min_receiver_corpus_units=20)

    assert records == []
    assert audit[0]["decision"] == "rejected"
    assert audit[0]["reject_reason"] == "thin_receiver_corpus"


def test_receiver_surprisal_caps_sender_receiver_daily_events() -> None:
    messages = []
    for i in range(20):
        messages.append(
            {
                "message_id": f"b{i}",
                "guild_id": "g",
                "channel_id": "c",
                "thread_id": None,
                "author_id": "bob",
                "timestamp": f"2026-07-06T{i // 2:02d}:{(i % 2) * 30:02d}:00+00:00",
                "content": f"bob receiver corpus artifact {i}",
            }
        )
    for i in range(7):
        messages.append(
            {
                "message_id": f"a{i}",
                "guild_id": "g",
                "channel_id": "c",
                "thread_id": None,
                "author_id": "alice",
                "timestamp": f"2026-07-06T{12 + (i * 11) // 60:02d}:{(i * 11) % 60:02d}:00+00:00",
                "content": f"hey bob intervention candidate {i}",
                "mention_user_ids": ["bob"],
            }
        )

    _units, records = build_receiver_surprisal(
        messages,
        min_receiver_corpus_units=20,
        max_daily_events_per_sender_receiver=2,
        min_receiver_threshold_scores=0,
        calibration_days=0,
    )

    alice_to_bob = [record for record in records if record.sender_user_id == "alice" and record.receiver_user_id == "bob"]
    assert len(alice_to_bob) == 2
    assert {record.frame["max_daily_events_per_sender_receiver"] for record in alice_to_bob} == {2}


def test_receiver_surprisal_uses_receiver_relative_percentile_threshold() -> None:
    messages = []
    for i in range(20):
        messages.append(
            {
                "message_id": f"b{i}",
                "guild_id": "g",
                "channel_id": "c",
                "thread_id": None,
                "author_id": "bob",
                "timestamp": f"2026-07-06T{i // 2:02d}:{(i % 2) * 30:02d}:00+00:00",
                "content": "alpha beta gamma receiver corpus",
            }
        )
    for i, text in enumerate([
        "alpha beta gamma receiver corpus",
        "alpha beta gamma receiver corpus",
        "xylophone quartz nebula rupture",
    ]):
        messages.append(
            {
                "message_id": f"a{i}",
                "guild_id": "g",
                "channel_id": "c",
                "thread_id": None,
                "author_id": "alice",
                "timestamp": f"2026-07-06T{12 + (i * 11) // 60:02d}:{(i * 11) % 60:02d}:00+00:00",
                "content": text,
                "mention_user_ids": ["bob"],
            }
        )

    _units, records = build_receiver_surprisal(
        messages,
        min_receiver_corpus_units=20,
        novelty_percentile=95,
        min_receiver_threshold_scores=2,
        max_daily_events_per_sender_receiver=0,
        calibration_days=0,
    )

    alice_to_bob = [record for record in records if record.sender_user_id == "alice" and record.receiver_user_id == "bob"]
    assert len(alice_to_bob) == 1
    assert alice_to_bob[0].surprisal_v1 >= alice_to_bob[0].theta_novel
    assert alice_to_bob[0].receiver_score_history_size == 2
    assert alice_to_bob[0].frame["novelty_percentile"] == 95


def test_receiver_surprisal_marks_calibration_phase_not_intervention_eligible() -> None:
    messages = []
    for i in range(20):
        messages.append(
            {
                "message_id": f"b{i}",
                "guild_id": "g",
                "channel_id": "c",
                "thread_id": None,
                "author_id": "bob",
                "timestamp": f"2026-07-06T{i // 2:02d}:{(i % 2) * 30:02d}:00+00:00",
                "content": "alpha beta gamma receiver corpus",
            }
        )
    for i in range(3):
        messages.append(
            {
                "message_id": f"a{i}",
                "guild_id": "g",
                "channel_id": "c",
                "thread_id": None,
                "author_id": "alice",
                "timestamp": f"2026-07-07T12:{i * 11:02d}:00+00:00",
                "content": "xylophone quartz nebula rupture",
                "mention_user_ids": ["bob"],
            }
        )

    _units, records = build_receiver_surprisal(
        messages,
        min_receiver_corpus_units=20,
        min_receiver_threshold_scores=0,
        max_daily_events_per_sender_receiver=0,
        calibration_days=42,
    )

    alice_to_bob = [record for record in records if record.sender_user_id == "alice" and record.receiver_user_id == "bob"]
    assert alice_to_bob
    assert {record.calibration_phase for record in alice_to_bob} == {True}
    assert {record.intervention_eligible for record in alice_to_bob} == {False}
    assert {record.frame["calibration_days"] for record in alice_to_bob} == {42}


def test_build_surprisal_writes_artifacts(tmp_path: Path) -> None:
    export_fixture(tmp_path)
    counts = build_surprisal(tmp_path, gap_minutes=10, recent_participants=3, top_k=5)

    assert counts["messages"] == 3
    assert counts["transmission_units"] == 3
    assert (tmp_path / "data" / "derived" / "transmission_units.jsonl").exists()
    assert (tmp_path / "data" / "derived" / "receiver_surprisal_v1.jsonl").exists()
    assert (tmp_path / "data" / "derived" / "receiver_surprisal_audit.jsonl").exists()


def test_weekly_review_writes_stratified_sample(tmp_path: Path) -> None:
    export_fixture(tmp_path)
    build_surprisal(
        tmp_path,
        gap_minutes=10,
        recent_participants=3,
        top_k=5,
        min_receiver_corpus_units=1,
        min_receiver_threshold_scores=0,
        novelty_percentile=0,
        calibration_days=0,
    )
    counts = build_weekly_review(tmp_path, sample_size=2, seed=1)

    assert counts["audit_rows"] >= 1
    assert (tmp_path / "data" / "review" / "weekly_surprisal_review.json").exists()


def test_export_content_normalizes_and_keeps_privacy_boundary(tmp_path: Path) -> None:
    # assemble a minimal private export tree
    raw = tmp_path / "data" / "raw"
    raw.mkdir(parents=True)
    (raw / "members_redacted.json").write_text(
        json.dumps(
            [
                {"user_id": "123", "display_name": "Defender", "bot": False},
                {"user_id": "456", "display_name": "Pixie", "bot": False},
            ]
        ),
        encoding="utf-8",
    )
    (raw / "channels.json").write_text(
        json.dumps(
            [{"channel_id": "c1", "name": "general", "type": "TextChannel"}]
        ),
        encoding="utf-8",
    )
    msgs = raw / "messages"
    msgs.mkdir()
    (msgs / "c1.jsonl").write_text(
        "\n".join(
            json.dumps(m)
            for m in [
                {
                    "message_id": "m1",
                    "author_id": "123",
                    "channel_id": "c1",
                    "timestamp": "2026-07-06T00:00:00+00:00",
                    "content": "hello <@456> world",
                    "mention_user_ids": ["456"],
                },
                {
                    "message_id": "m2",
                    "author_id": "456",
                    "channel_id": "c1",
                    "timestamp": "2026-07-06T00:01:00+00:00",
                    "content": "hi defender",
                },
            ]
        ),
        encoding="utf-8",
    )

    out = tmp_path / "out"
    result = build_content_export(tmp_path, out)

    assert result["total_messages"] == 2

    archive = json.loads((out / "data" / "public" / "content" / "archive.json").read_text())
    assert archive["schema"] == "ori-discord-mirror-v1"
    assert len(archive["message"]) == 2

    first = archive["message"][0]
    assert first["user"] == "Pixie"
    assert first["message"] == "hi defender"
    assert first["channel"] == "general"
    # the <@456> inline mention in m1 must be sanitized to @user
    defender_msg = next(m for m in archive["message"] if m["user"] == "Defender")
    assert "<@" not in defender_msg["message"]
    assert defender_msg["message"] == "hello @user world"
    # privacy boundary: no numeric user_id anywhere in published content
    # (field-level or inside message text as <@ID>)
    raw_members = json.loads(
        (tmp_path / "data" / "raw" / "members_redacted.json").read_text()
    )
    idset = {m["user_id"] for m in raw_members}
    dump = json.dumps(archive)
    leaked = [i for i in idset if i in dump]
    assert leaked == [], f"user ids leaked: {leaked}"

    # public-safe variant drops message text but keeps pseudonyms
    safe = json.loads(
        (out / "data" / "public" / "content" / "archive_public_safe.json").read_text()
    )
    assert all("message" not in row for row in safe["message"])
    assert any(row["user"] == "Defender" for row in safe["message"])

    # private copy also carries content
    priv = json.loads((tmp_path / "data" / "content" / "archive.json").read_text())
    assert priv["message"][0]["message"] == "hi defender"
