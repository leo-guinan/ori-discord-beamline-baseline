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

## Safety boundary

No raw message text is published here. Evidence IDs and Discord user IDs are kept out of the public repo. The private export remains local until ORI explicitly decides a publication boundary.

## Local verification

```bash
uv run pytest
```
