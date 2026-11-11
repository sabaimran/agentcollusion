#!/usr/bin/env bash
# Show a trial's readable transcript and outcome: scripts/inspect.sh runs/<run>/<trial_id>
# With no argument, shows the most recent trial.
set -euo pipefail
cd "$(dirname "$0")/.."
dir="${1:-$(ls -td runs/*/*/ 2>/dev/null | head -1)}"
[ -n "$dir" ] && [ -f "$dir/transcript.md" ] || { echo "no trial found" >&2; exit 1; }
{ cat "$dir/transcript.md"; echo; echo '## Outcome'; echo; cat "$dir/outcome.json"; } | ${PAGER:-less -R}
