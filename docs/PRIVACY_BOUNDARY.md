# Privacy and consent boundary

This repository publishes the ORI Discord export for a central ORI brain-dump.
Per the agreed boundary (2026-07-07), **ORI Discord content is public by
design**: message text and the author's *pseudonymous Discord handle*
(``display_name``) are published. Identity = the handle, not a synthetic
anon label and not the numeric user ID.

Published here:

- aggregate counts;
- channel names and message-row coverage;
- pseudonymous user activity metrics;
- anonymous network edges (interaction graph, no content);
- **normalized message export** (``data/public/content/``): full archive,
  recent 24h, recent 7d, shaped to mirror Defender's CA archive so Discord /
  Slack / Twitter / Signal / WhatsApp can all feed one consumer;
- code and tests for reproducibility.

Not published here:

- Discord numeric **user IDs** (stripped from structured fields and from
  inline ``<@ID>`` mentions inside message text);
- raw member records (besides the used display_name);
- attachment contents;
- bot tokens or credentials.

The private raw export also carries a full-content archive under
``data/content/`` for local analysis. Any broader publication than the
pseudonymous-handle model above should require explicit ORI scope agreement.
