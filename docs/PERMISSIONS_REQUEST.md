# Discord permissions request

## What the bot needs

Minimum Discord bot permissions:

- View Channels
- Read Message History
- Send Messages

Permission integer: `68608`.

Privileged gateway intents needed in the Discord Developer Portal:

- Message Content Intent: needed to export message text for private/local analysis and to build transmission units.
- Server Members Intent: needed for complete redacted member/role topology.

Do **not** grant Administrator. Do **not** grant Manage Messages, Manage Channels, Manage Roles, Kick, Ban, or Webhooks unless a later feature explicitly requires them.

## Channel access model

The bot only exports channels its Discord role can see. To include currently missing channels, give the bot's role channel-level access equivalent to:

- View Channel: allowed
- Read Message History: allowed
- Send Messages: allowed only where status/report messages are desired

For private channels, explicitly add the bot role to the channel or category permission overwrites. Category-level access is easiest when the server wants a full-category export; channel-level access is safer for a staged pilot.

## Suggested staged permission grant

1. Keep the bot restricted to the already-visible public/general surface.
2. Add access to one additional category or a small set of project/log channels.
3. Run a fresh private backfill and compare coverage counts.
4. Review the public-safe aggregate output before any raw data is shared.
5. Expand only after ORI agrees the analysis is useful and the privacy boundary is understood.

## What elevated access enables

- More complete channel coverage.
- Better receiver-relative novelty estimates, because each receiver has a fuller prior corpus.
- Fewer false thin-corpus suppressions.
- Better direct/indirect graph structure.

It does not imply public raw-data publication. Collection, analysis, and publication are separate gates.
