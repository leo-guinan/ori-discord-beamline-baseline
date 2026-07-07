from __future__ import annotations

import hashlib
import math
import re
from collections import defaultdict, deque
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_'-]{2,}")
STOPWORDS = {
    "about", "after", "again", "also", "because", "been", "being", "could", "does", "doing",
    "from", "have", "here", "into", "just", "like", "more", "need", "only", "over", "same",
    "some", "than", "that", "their", "them", "then", "there", "these", "they", "this", "those",
    "through", "what", "when", "where", "which", "while", "with", "would", "your",
}


def _parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _tokens(text: str) -> list[str]:
    return [t.lower().strip("'-") for t in TOKEN_RE.findall(text) if t.lower() not in STOPWORDS]


def _unit_id(message_ids: list[str]) -> str:
    body = ":".join(message_ids).encode()
    return hashlib.sha256(body).hexdigest()[:16]


def _text_vector(text: str, *, dims: int = 512) -> dict[int, float]:
    counts: dict[int, float] = defaultdict(float)
    for token in _tokens(text):
        digest = hashlib.blake2b(token.encode(), digest_size=8).digest()
        idx = int.from_bytes(digest, "big") % dims
        counts[idx] += 1.0
    norm = math.sqrt(sum(v * v for v in counts.values()))
    if not norm:
        return {}
    return {k: v / norm for k, v in counts.items()}


def _cosine(a: dict[int, float], b: dict[int, float]) -> float:
    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(k, 0.0) for k, v in a.items())


def _concept_ids(text: str, receiver_texts: list[str], *, limit: int = 8) -> list[str]:
    receiver_vocab = set()
    for chunk in receiver_texts:
        receiver_vocab.update(_tokens(chunk))
    counts: dict[str, int] = defaultdict(int)
    for token in _tokens(text):
        if token not in receiver_vocab:
            counts[token] += 1
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:limit]
    return [f"concept:{token}" for token, _ in ranked]


@dataclass(frozen=True)
class TransmissionUnit:
    unit_id: str
    author_id: str
    guild_id: str | None
    channel_id: str
    thread_id: str | None
    start_timestamp: str
    end_timestamp: str
    message_ids: list[str]
    text: str
    reply_to: str | None = None
    mention_user_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ReceiverSurprisalRecord:
    unit_id: str
    message_ids: list[str]
    sender_user_id: str
    receiver_user_id: str
    candidate_reason: str
    surprisal_v1: float
    theta_novel: float
    novelty_percentile: float
    receiver_score_history_size: int
    calibration_phase: bool
    intervention_eligible: bool
    max_similarity: float
    receiver_corpus_units: int
    nearest_unit_ids: list[str]
    concept_ids: list[str]
    frame: dict[str, Any]
    transform: str = "receiver_embedding_novelty_v1"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def build_transmission_units(messages: list[dict[str, Any]], *, gap_minutes: int = 10) -> list[TransmissionUnit]:
    grouped: dict[tuple[str | None, str], list[dict[str, Any]]] = defaultdict(list)
    for message in messages:
        if not message.get("author_id"):
            continue
        key = (message.get("thread_id") or message.get("channel_id"), str(message.get("channel_id")))
        grouped[key].append(message)

    units: list[TransmissionUnit] = []
    max_gap = gap_minutes * 60
    for rows in grouped.values():
        rows = sorted(rows, key=lambda row: row.get("timestamp") or "")
        current: list[dict[str, Any]] = []
        for row in rows:
            row_ts = _parse_ts(row.get("timestamp"))
            prev = current[-1] if current else None
            prev_ts = _parse_ts(prev.get("timestamp")) if prev else None
            same_author = prev and prev.get("author_id") == row.get("author_id")
            close = bool(row_ts and prev_ts and (row_ts - prev_ts).total_seconds() <= max_gap)
            if current and not (same_author and close):
                units.append(_make_unit(current))
                current = []
            current.append(row)
        if current:
            units.append(_make_unit(current))
    return sorted(units, key=lambda unit: unit.start_timestamp)


def _make_unit(rows: list[dict[str, Any]]) -> TransmissionUnit:
    first, last = rows[0], rows[-1]
    message_ids = [str(row["message_id"]) for row in rows]
    mentions = sorted({str(uid) for row in rows for uid in row.get("mention_user_ids", [])})
    texts = [str(row.get("content") or "").strip() for row in rows]
    return TransmissionUnit(
        unit_id=_unit_id(message_ids),
        author_id=str(first["author_id"]),
        guild_id=first.get("guild_id"),
        channel_id=str(first["channel_id"]),
        thread_id=first.get("thread_id"),
        start_timestamp=str(first.get("timestamp") or ""),
        end_timestamp=str(last.get("timestamp") or first.get("timestamp") or ""),
        message_ids=message_ids,
        text="\n".join(text for text in texts if text),
        reply_to=next((str(row["reply_to"]) for row in rows if row.get("reply_to")), None),
        mention_user_ids=mentions,
    )


def build_receiver_surprisal(
    messages: list[dict[str, Any]],
    *,
    gap_minutes: int = 10,
    recent_participants: int = 3,
    top_k: int = 5,
    min_receiver_corpus_units: int = 20,
    max_daily_events_per_sender_receiver: int = 5,
    novelty_percentile: float = 95.0,
    min_receiver_threshold_scores: int = 20,
    calibration_days: int = 42,
) -> tuple[list[TransmissionUnit], list[ReceiverSurprisalRecord]]:
    units, records, _audit = build_receiver_surprisal_audit(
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
    return units, records


def build_receiver_surprisal_audit(
    messages: list[dict[str, Any]],
    *,
    gap_minutes: int = 10,
    recent_participants: int = 3,
    top_k: int = 5,
    min_receiver_corpus_units: int = 20,
    max_daily_events_per_sender_receiver: int = 5,
    novelty_percentile: float = 95.0,
    min_receiver_threshold_scores: int = 20,
    calibration_days: int = 42,
) -> tuple[list[TransmissionUnit], list[ReceiverSurprisalRecord], list[dict[str, Any]]]:
    units = build_transmission_units(messages, gap_minutes=gap_minutes)
    calibration_start = _first_unit_datetime(units)
    unit_by_message = {mid: unit for unit in units for mid in unit.message_ids}
    author_units: dict[str, list[tuple[TransmissionUnit, dict[int, float]]]] = defaultdict(list)
    recent_by_frame: dict[tuple[str, str | None], deque[str]] = defaultdict(lambda: deque(maxlen=recent_participants * 4))
    emitted_by_sender_receiver_day: dict[tuple[str, str, str], int] = defaultdict(int)
    receiver_score_history: dict[str, list[float]] = defaultdict(list)
    records: list[ReceiverSurprisalRecord] = []
    audit: list[dict[str, Any]] = []

    for unit in units:
        if not unit.text.strip():
            _remember_recent(recent_by_frame[(unit.channel_id, unit.thread_id)], unit.author_id)
            continue
        candidates = _candidate_receivers(unit, unit_by_message, recent_by_frame[(unit.channel_id, unit.thread_id)], recent_participants)
        vector = _text_vector(unit.text)
        for receiver_id, reason in candidates:
            receiver_corpus = author_units.get(receiver_id, [])
            if len(receiver_corpus) < min_receiver_corpus_units:
                audit.append(_audit_row(unit, receiver_id, reason, decision="rejected", reject_reason="thin_receiver_corpus", receiver_corpus_units=len(receiver_corpus)))
                continue
            ranked = sorted(
                ((_cosine(vector, receiver_vec), receiver_unit) for receiver_unit, receiver_vec in receiver_corpus),
                key=lambda item: item[0],
                reverse=True,
            )[:top_k]
            max_similarity = ranked[0][0] if ranked else 0.0
            surprisal = round(1.0 - max(0.0, min(1.0, max_similarity)), 6)
            score_history = receiver_score_history[receiver_id]
            nearest_unit_ids = [item[1].unit_id for item in ranked]
            if len(score_history) < min_receiver_threshold_scores:
                audit.append(
                    _audit_row(
                        unit,
                        receiver_id,
                        reason,
                        decision="rejected",
                        reject_reason="threshold_warmup",
                        receiver_corpus_units=len(receiver_corpus),
                        surprisal_v1=surprisal,
                        max_similarity=round(max_similarity, 6),
                        receiver_score_history_size=len(score_history),
                        nearest_unit_ids=nearest_unit_ids,
                    )
                )
                score_history.append(surprisal)
                continue
            theta_novel = round(_percentile(score_history, novelty_percentile), 6)
            score_history.append(surprisal)
            if surprisal < theta_novel:
                audit.append(
                    _audit_row(
                        unit,
                        receiver_id,
                        reason,
                        decision="rejected",
                        reject_reason="below_receiver_theta",
                        receiver_corpus_units=len(receiver_corpus),
                        surprisal_v1=surprisal,
                        theta_novel=theta_novel,
                        max_similarity=round(max_similarity, 6),
                        receiver_score_history_size=len(score_history) - 1,
                        nearest_unit_ids=nearest_unit_ids,
                    )
                )
                continue
            day_key = (unit.author_id, receiver_id, _unit_day(unit))
            if max_daily_events_per_sender_receiver > 0 and emitted_by_sender_receiver_day[day_key] >= max_daily_events_per_sender_receiver:
                audit.append(
                    _audit_row(
                        unit,
                        receiver_id,
                        reason,
                        decision="rejected",
                        reject_reason="sender_receiver_daily_cap",
                        receiver_corpus_units=len(receiver_corpus),
                        surprisal_v1=surprisal,
                        theta_novel=theta_novel,
                        max_similarity=round(max_similarity, 6),
                        receiver_score_history_size=len(score_history) - 1,
                        nearest_unit_ids=nearest_unit_ids,
                    )
                )
                continue
            calibration_phase = _in_calibration_phase(unit, calibration_start, calibration_days)
            nearest_units = [item[1] for item in ranked]
            nearest_texts = [item.text for item in nearest_units]
            records.append(
                ReceiverSurprisalRecord(
                    unit_id=unit.unit_id,
                    message_ids=unit.message_ids,
                    sender_user_id=unit.author_id,
                    receiver_user_id=receiver_id,
                    candidate_reason=reason,
                    surprisal_v1=surprisal,
                    theta_novel=theta_novel,
                    novelty_percentile=novelty_percentile,
                    receiver_score_history_size=len(score_history) - 1,
                    calibration_phase=calibration_phase,
                    intervention_eligible=not calibration_phase,
                    max_similarity=round(max_similarity, 6),
                    receiver_corpus_units=len(receiver_corpus),
                    nearest_unit_ids=[item.unit_id for item in nearest_units],
                    concept_ids=_concept_ids(unit.text, nearest_texts),
                    frame={
                        "guild_id": unit.guild_id,
                        "channel_id": unit.channel_id,
                        "thread_id": unit.thread_id,
                        "time_window": {"start": unit.start_timestamp, "end": unit.end_timestamp},
                        "observed_from": "receiver_candidate_index",
                        "direction": "sender_to_receiver",
                        "top_k": top_k,
                        "min_receiver_corpus_units": min_receiver_corpus_units,
                        "max_daily_events_per_sender_receiver": max_daily_events_per_sender_receiver,
                        "novelty_percentile": novelty_percentile,
                        "min_receiver_threshold_scores": min_receiver_threshold_scores,
                        "calibration_days": calibration_days,
                        "calibration_start": calibration_start.isoformat() if calibration_start else None,
                    },
                )
            )
            emitted_by_sender_receiver_day[day_key] += 1
            audit.append(
                _audit_row(
                    unit,
                    receiver_id,
                    reason,
                    decision="accepted",
                    reject_reason=None,
                    receiver_corpus_units=len(receiver_corpus),
                    surprisal_v1=surprisal,
                    theta_novel=theta_novel,
                    max_similarity=round(max_similarity, 6),
                    receiver_score_history_size=len(score_history) - 1,
                    nearest_unit_ids=[item.unit_id for item in nearest_units],
                    intervention_eligible=not calibration_phase,
                    calibration_phase=calibration_phase,
                )
            )
        author_units[unit.author_id].append((unit, vector))
        _remember_recent(recent_by_frame[(unit.channel_id, unit.thread_id)], unit.author_id)

    return units, records, audit


def _first_unit_datetime(units: list[TransmissionUnit]) -> datetime | None:
    parsed = [_parse_ts(unit.start_timestamp) for unit in units]
    valid = [value for value in parsed if value is not None]
    return min(valid) if valid else None


def _audit_row(
    unit: TransmissionUnit,
    receiver_id: str,
    candidate_reason: str,
    *,
    decision: str,
    reject_reason: str | None,
    receiver_corpus_units: int,
    surprisal_v1: float | None = None,
    theta_novel: float | None = None,
    max_similarity: float | None = None,
    receiver_score_history_size: int | None = None,
    nearest_unit_ids: list[str] | None = None,
    calibration_phase: bool | None = None,
    intervention_eligible: bool | None = None,
) -> dict[str, Any]:
    return {
        "unit_id": unit.unit_id,
        "message_ids": unit.message_ids,
        "sender_user_id": unit.author_id,
        "receiver_user_id": receiver_id,
        "candidate_reason": candidate_reason,
        "decision": decision,
        "reject_reason": reject_reason,
        "surprisal_v1": surprisal_v1,
        "theta_novel": theta_novel,
        "max_similarity": max_similarity,
        "receiver_corpus_units": receiver_corpus_units,
        "receiver_score_history_size": receiver_score_history_size,
        "nearest_unit_ids": nearest_unit_ids or [],
        "calibration_phase": calibration_phase,
        "intervention_eligible": intervention_eligible,
        "frame": {
            "guild_id": unit.guild_id,
            "channel_id": unit.channel_id,
            "thread_id": unit.thread_id,
            "time_window": {"start": unit.start_timestamp, "end": unit.end_timestamp},
            "direction": "sender_to_receiver",
        },
    }


def _in_calibration_phase(unit: TransmissionUnit, calibration_start: datetime | None, calibration_days: int) -> bool:
    if calibration_days <= 0 or calibration_start is None:
        return False
    current = _parse_ts(unit.start_timestamp)
    if current is None:
        return False
    return (current - calibration_start).days < calibration_days


def _unit_day(unit: TransmissionUnit) -> str:
    parsed = _parse_ts(unit.start_timestamp)
    if parsed:
        return parsed.date().isoformat()
    return unit.start_timestamp[:10]


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    bounded = max(0.0, min(100.0, percentile))
    if bounded == 0.0:
        return ordered[0]
    index = math.ceil((bounded / 100.0) * len(ordered)) - 1
    return ordered[max(0, min(index, len(ordered) - 1))]


def _remember_recent(recent: deque[str], author_id: str) -> None:
    if author_id in recent:
        recent.remove(author_id)
    recent.appendleft(author_id)


def _candidate_receivers(
    unit: TransmissionUnit,
    unit_by_message: dict[str, TransmissionUnit],
    recent: deque[str],
    recent_participants: int,
) -> list[tuple[str, str]]:
    candidates: dict[str, str] = {}
    if unit.reply_to and unit.reply_to in unit_by_message:
        target = unit_by_message[unit.reply_to].author_id
        if target != unit.author_id:
            candidates[target] = "reply"
    for uid in unit.mention_user_ids:
        if uid != unit.author_id:
            candidates.setdefault(uid, "mention")
    for uid in recent:
        if uid != unit.author_id and len(candidates) < recent_participants:
            candidates.setdefault(uid, "recent_same_frame")
    return list(candidates.items())[:recent_participants]
