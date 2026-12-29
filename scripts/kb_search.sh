#!/usr/bin/env bash
# Search this profile's WoW Forever knowledge base (markdown notes plus the
# cron-refreshed files under knowledge/live/).
#
#   bash "$HERMES_HOME/scripts/kb_search.sh" "<term>" [more terms...]
#
# Resolves its own location, so it works under any profile name and whether
# HERMES_HOME points at the profile or at the Hermes root. Several terms are
# matched as alternatives (OR). Prints matching lines with file and line number.
set -uo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
profile=$(dirname "$here")

if (( $# == 0 )); then
  echo "usage: kb_search.sh <term> [more terms...]" >&2
  exit 2
fi

dirs=()
for d in "$profile/knowledge" "${HERMES_HOME:-/nonexistent}/knowledge"; do
  [[ -d $d ]] && dirs+=("$d")
done
if (( ${#dirs[@]} == 0 )); then
  echo "kb_search.sh: no knowledge/ folder next to $here" >&2
  exit 1
fi

args=()
for t in "$@"; do args+=(-e "$t"); done
grep -r -i -n -I --include='*.md' --include='*.txt' --include='*.log' "${args[@]}" "${dirs[@]}" 2>/dev/null \
  | sed "s|^$profile/||" | awk '!seen[$0]++' | head -n 80
exit 0
