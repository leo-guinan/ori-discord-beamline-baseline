#!/usr/bin/env bash
# Regenerate the normalized public content export (issue #1) from a private
# Discord export tree. The output JSON files are large generated artifacts
# (full message history) and are gitignored — run this to (re)produce them
# for the central ORI brain-dump ingestion, or wire it into CI.
#
# Usage:
#   ./scripts/generate_content.sh <private-export-root> [public-repo-root]
set -euo pipefail
priv_root="${1:?usage: generate_content.sh <private-export-root> [public-repo-root]}"
pub_root="${2:-.}"
here="$(cd "$(dirname "$0")/.." && pwd)"
cd "$here"
source .venv/bin/activate 2>/dev/null || true
python -m beamline_discord_exporter.cli export-content --root "$priv_root" --out "$pub_root"
echo "wrote: $pub_root/data/public/content/{archive,recent_24h,recent_7d,archive_public_safe}.json"
