#!/usr/bin/env bash
# Search this profile's WoW Forever knowledge base (markdown notes plus the
# cron-refreshed files under knowledge/live/).
#
#   bash "$HERMES_HOME/scripts/kb_search.sh" "<term>" [more terms...]
#   bash "$HERMES_HOME/scripts/kb_search.sh" --quest <id or name>
#
# Inside a HUD turn, a question about a quest also gets a quest card from the
# local index (data/quests.sqlite, built by quest_index_build.py).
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

if [[ $1 == --quest ]]; then
  shift
  exec python3 "$here/quest_lookup.py" --profile "$profile" "$@"
fi

roots=()
for d in "$profile/knowledge" "${HERMES_HOME:-/nonexistent}/knowledge"; do
  [[ -d $d ]] && roots+=("$d")
done
if (( ${#roots[@]} == 0 )); then
  echo "kb_search.sh: no knowledge/ folder next to $here" >&2
  exit 1
fi

# The shipped notes are always searched. Cron output under knowledge/live/
# (and the legacy knowledge/cache/) is optional and is skipped when missing.
dirs=()
shopt -s nullglob dotglob
for d in "${roots[@]}"; do
  for entry in "$d"/*; do
    name=${entry##*/}
    if [[ $name != live && $name != cache && ( -f $entry || -d $entry ) ]]; then
      dirs+=("$entry")
    fi
  done
  for optional in "$d/cache" "$d/live"; do
    if [[ -d $optional ]]; then dirs+=("$optional"); fi
  done
done
shopt -u nullglob dotglob
(( ${#dirs[@]} )) || exit 0

args=()
for t in "$@"; do args+=(-e "$t"); done
hits=$(grep -H -r -i -n -I --include='*.md' --include='*.txt' --include='*.log' "${args[@]}" -- "${dirs[@]}" 2>/dev/null \
  | sed "s|^$profile/||" | awk '!seen[$0]++' | head -n 400)

# Inside a HermesVale HUD turn, kb_reply_card.py reads that turn's question
# (read-only) and appends a short reply card for the character's faction.
if command -v python3 >/dev/null 2>&1 && [[ -f $here/kb_reply_card.py ]]; then
  printf '%s' "$hits" | python3 "$here/kb_reply_card.py" "$profile" "$@" && exit 0
fi
[[ -n $hits ]] && printf '%s\n' "$hits" | head -n 80
exit 0
