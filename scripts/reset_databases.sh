#!/usr/bin/env bash
# Reset Tab2 "My Databases" registry to empty. Backup first if you care about local entries.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
TARGET="$APP_ROOT/backend/data/databases.json"
mkdir -p "$(dirname "$TARGET")"
printf '%s\n' '{"databases": []}' > "$TARGET"
echo "Reset $TARGET to empty list."
