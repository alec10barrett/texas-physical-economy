#!/bin/sh
# Install (or remove with --uninstall) the nightly data pipeline on macOS.
# It writes ~/Library/LaunchAgents/com.texaslandcheck.pipeline.plist and
# loads it. Nothing else on the machine is changed.
set -e
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
DEST="$HOME/Library/LaunchAgents/com.texaslandcheck.pipeline.plist"
if [ "$1" = "--uninstall" ]; then
  launchctl unload "$DEST" 2>/dev/null || true
  rm -f "$DEST"
  echo "removed $DEST"
  exit 0
fi
mkdir -p "$REPO/data/pipeline" "$HOME/Library/LaunchAgents"
sed "s#{{REPO}}#$REPO#g" "$REPO/scripts/launchd/com.texaslandcheck.pipeline.plist.template" > "$DEST"
launchctl unload "$DEST" 2>/dev/null || true
launchctl load "$DEST"
echo "installed: runs every night at 03:30. Log: $REPO/data/pipeline/launchd.log"
echo "Check it with: $REPO/.venv/bin/python $REPO/src/pipeline/cli.py status"
