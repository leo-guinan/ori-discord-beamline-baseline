# ORI Discord Beamline Baseline

Public-safe baseline export and initial network analysis for the ORI Discord Beamline permission request.

This repo intentionally does **not** include raw Discord message content, attachment contents, Discord user IDs, or raw private JSONL exports. It contains:

- the exporter/analyzer code used for the baseline;
- aggregate visible-surface counts;
- channel topology and exported-history coverage;
- anonymized user activity rows (`user_001`, `user_002`, ...);
- anonymized direct/indirect relationship edges;
- anonymized receiver-surprisal calibration records.

The purpose is to show what the bot can currently see, what analysis is being run, and exactly why elevated channel permissions are being requested.

## Current baseline

Source: private export regenerated 2026-07-07T12:45:11Z (latest_export_update_receipt.json). Two channels remain inaccessible (🔐tasshin-log, computational-sandbox-class — see docs/PERMISSIONS_REQUEST.md).

- Channel topology visible to bot: 91
- Channels with exported message history: 78
- Exported thread files: 39
- Current redacted members visible: 111
- Distinct historical authors in exported rows: 127
- Message/thread rows exported: 79698
- Direct interaction events (reply/mention/reaction): 29501
- Direct relationship pairs (undirected, aggregated): 653
- Indirect/co-presence edges: 5285
- Transmission units: 32146
- Receiver-surprisal emitted records: 2043
- Public interaction graph: 80 nodes, 603 edges (top-80 by weighted degree; see docs/interaction_graph_public.html)

## Public data files

- `data/public/baseline_summary.json` — aggregate counts and time range.
- `data/public/channels_visible.csv` — channel names/types and whether history was exported.
- `data/public/threads_visible.csv` — thread-file counts only.
- `data/public/users_anonymous_activity.csv` — anonymous user activity metrics.
- `data/public/direct_edges_anonymous.csv` — anonymous direct reply/mention/reaction edges.
- `data/public/indirect_edges_anonymous.csv` — anonymous co-presence edges.
- `data/public/receiver_surprisal_anonymous.csv` — anonymous dropped-signal calibration records.
- `data/public/content/archive.json` — normalized full message export (issue #1; see below).

## Issue #1 — normalized public content export (Defender / Omar)

Issue: https://github.com/leo-guinan/ori-discord-beamline-baseline/issues/1

A normalized message export, shaped to mirror Defender's CA archive so
Discord / Slack / Twitter / Signal / WhatsApp all feed one consumer.

Generate (runs on the private export, writes into this repo):

    beamline-discord export-content --root <private export> --out .

Outputs under ``data/public/content/``: ``archive.json`` (full history),
``recent_24h.json``, ``recent_7d.json`` (windowed), ``archive_public_safe.json``
(no message text). Each record: ``{id, user, message, timestamp, channel,
mentions, reply_to, reactions}``. ``user`` is the pseudonymous Discord handle;
numeric user IDs are excluded (including from inline ``<@ID>`` mentions in the
text). The exact mirror schema is flagged for Defender confirmation — the CA
archive was unreachable at build time. ``sync --private-root <export> --push``
regenerates both the interaction graph and this content export every publish.

## Safety boundary

ORI Discord content is public by design: message text and the author's
pseudonymous Discord handle are published. No raw message text, no numeric
Discord user IDs (stripped from fields and from inline ``<@ID>`` mentions),
no raw member records, no bot tokens. The private export remains local for
full-content analysis.

## Local verification

```bash
uv run pytest
```
