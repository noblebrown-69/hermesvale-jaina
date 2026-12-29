#!/usr/bin/env bash
# Install the Jaina Hermes profile distribution and wire it to the HermesVale HUD.
#
#   ./install.sh                 install or update profile "jaina"
#   ./install.sh --name NAME     use another profile name (lowercased, as Hermes stores it)
#   ./install.sh --source DIR    install from a local checkout instead of GitHub (fresh installs)
#   ./install.sh --no-hud        skip writing the HermesVale config
#   ./install.sh --no-quests     skip building the local quest index
#
# Safe to re-run: an existing key is kept, an existing HUD config is merged, not replaced,
# and cron jobs are resumed only on a fresh install, so jobs you paused stay paused.
set -euo pipefail

REPO_URL="https://github.com/noblebrown-69/hermesvale-jaina"
REPO_SLUG="noblebrown-69/hermesvale-jaina"
PROFILE="jaina"
SOURCE=""
SOURCE_GIVEN=0
WRITE_HUD=1
BUILD_QUESTS=1
GATEWAY="http://127.0.0.1:8642"

while (( $# )); do
  case $1 in
    --name) PROFILE=${2:?--name needs a value}; shift 2 ;;
    --source) SOURCE=${2:?--source needs a value}; SOURCE_GIVEN=1; shift 2 ;;
    --no-hud) WRITE_HUD=0; shift ;;
    --no-quests) BUILD_QUESTS=0; shift ;;
    -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
    *) echo "install.sh: unknown option: $1" >&2; exit 2 ;;
  esac
done

say() { printf '%s\n' "$*"; }
die() { printf 'install.sh: %s\n' "$*" >&2; exit 1; }

# Temp files cleaned up on any exit.
TMP_ENV=""
TMP_CFG=""
cleanup() {
  [[ -n "$TMP_ENV" && -e "$TMP_ENV" ]] && rm -f "$TMP_ENV"
  [[ -n "$TMP_CFG" && -e "$TMP_CFG" ]] && rm -f "$TMP_CFG"
  return 0
}
trap cleanup EXIT

# Hermes stores profile names lowercased; mirror that so paths match.
PROFILE=${PROFILE,,}
[[ "$PROFILE" =~ ^[a-z0-9][a-z0-9_-]*$ ]] || die "invalid profile name '$PROFILE' (use letters, digits, '-' or '_')"
[[ "$PROFILE" != default ]] || die "'default' is the root Hermes profile; choose another --name"

# Hermes root: HERMES_HOME if set (it may point at the root or at a profile), else ~/.hermes.
ROOT=${HERMES_HOME:-$HOME/.hermes}
if [[ "$ROOT" == */profiles/* ]]; then ROOT=${ROOT%%/profiles/*}; fi
PDIR="$ROOT/profiles/$PROFILE"

HERMES=""
for c in hermes "$HOME/.local/bin/hermes"; do
  if command -v "$c" >/dev/null 2>&1; then HERMES=$c; break; fi
done
[[ -n "$HERMES" ]] || die "hermes not found on PATH or in ~/.local/bin"
command -v openssl >/dev/null 2>&1 || die "openssl is required to generate the API key"
command -v python3 >/dev/null 2>&1 || die "python3 is required to edit the HUD config"

hermes_cli() { env -u LD_LIBRARY_PATH "$HERMES" "$@"; }

here=$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)
if [[ -z "$SOURCE" ]]; then
  if [[ -n "$here" && -f "$here/distribution.yaml" ]]; then SOURCE=$here; else SOURCE=$REPO_URL; fi
fi

# 1. Install or update the profile.
FRESH=0
if [[ -d "$PDIR" && -f "$PDIR/distribution.yaml" ]]; then
  recorded=$(python3 - "$PDIR/distribution.yaml" <<'PY'
import sys
src = ""
try:
    import yaml
    src = (yaml.safe_load(open(sys.argv[1], encoding="utf-8")) or {}).get("source", "") or ""
except Exception:
    for line in open(sys.argv[1], encoding="utf-8"):
        if line.startswith("source:"):
            src = line.split(":", 1)[1].strip().strip("'\"")
print(src)
PY
)
  norm() { local s=${1%/}; s=${s%.git}; s=${s#https://}; s=${s#http://}; s=${s#git@github.com:}; s=${s#github.com/}; printf '%s' "$s"; }
  rec_n=$(norm "$recorded")
  ok=0
  [[ "$rec_n" == "$REPO_SLUG" ]] && ok=1
  [[ -n "$here" && "$rec_n" == "$(norm "$here")" ]] && ok=1
  [[ -n "$recorded" && "$rec_n" == "$(norm "$SOURCE")" ]] && ok=1
  if (( ! ok )); then
    die "profile '$PROFILE' at $PDIR was installed from '${recorded:-unknown}', not from $REPO_SLUG; refusing to update it (use --name)"
  fi
  if (( SOURCE_GIVEN )); then
    say "Note: --source is ignored on update; 'hermes profile update' re-pulls from the recorded source '$recorded'."
  fi
  say "Updating existing profile '$PROFILE' (config.yaml, memories and .env are kept)"
  hermes_cli profile update "$PROFILE" -y >/dev/null
elif [[ -d "$PDIR" ]]; then
  die "profile '$PROFILE' already exists at $PDIR but was not installed from this distribution; refusing to overwrite it (use --name)"
else
  FRESH=1
  say "Installing profile '$PROFILE' from $SOURCE"
  hermes_cli profile install "$SOURCE" --name "$PROFILE" -y >/dev/null
fi
[[ -f "$PDIR/distribution.yaml" ]] || die "install did not produce $PDIR/distribution.yaml"
# Create the folders for cron output now; existing content is kept.
mkdir -p "$PDIR/knowledge/live" "$PDIR/knowledge/live/cache/weekly"

# Local quest index, built here from a pinned QuestieDB release. Optional: without it
# Jaina answers from the notes alone.
if (( BUILD_QUESTS )) && [[ -f "$PDIR/data/quest-update/state.json" && -f "$PDIR/scripts/quest_update.py" ]]; then
  # Automatic updates are on; rebuilding the pinned release could go backwards.
  python3 "$PDIR/scripts/quest_update.py" || say "WARNING: quest update check failed; run later: python3 $PDIR/scripts/quest_update.py"
elif (( BUILD_QUESTS )) && [[ -f "$PDIR/scripts/quest_index_build.py" ]]; then
  python3 "$PDIR/scripts/quest_index_build.py" || say "WARNING: quest index not built; run later: python3 $PDIR/scripts/quest_index_build.py"
fi

# 2. API key: generate once, straight into the profile's .env, never printed.
ENV_FILE="$PDIR/.env"
umask 077
touch "$ENV_FILE"
chmod 600 "$ENV_FILE"
KEY_RE='^[[:space:]]*(export[[:space:]]+)?API_SERVER_KEY='
if grep -Eq "${KEY_RE}[[:space:]]*[^[:space:]]" "$ENV_FILE"; then
  say "API_SERVER_KEY already set in $ENV_FILE (kept)"
else
  TMP_ENV=$(mktemp "$PDIR/.env.XXXXXX")
  grep -Ev "$KEY_RE" "$ENV_FILE" > "$TMP_ENV" || true
  if [[ -s "$TMP_ENV" && -n "$(tail -c1 "$TMP_ENV")" ]]; then printf '\n' >> "$TMP_ENV"; fi
  printf 'API_SERVER_KEY=%s\n' "$(openssl rand -hex 32)" >> "$TMP_ENV"
  chmod 600 "$TMP_ENV"
  mv "$TMP_ENV" "$ENV_FILE"
  TMP_ENV=""
  say "API_SERVER_KEY generated in $ENV_FILE (mode 600)"
fi
chmod 600 "$ENV_FILE"

# 3. Resume the shipped cron jobs only on a fresh install (distributions install them paused).
#    On re-runs, jobs the user paused on purpose stay paused.
JOBS="$PDIR/cron/jobs.json"
if [[ -f "$JOBS" ]]; then
  if (( FRESH )); then
    ids=$(python3 - "$JOBS" <<'PY'
import json, sys
for j in json.load(open(sys.argv[1])).get("jobs", []):
    if str(j.get("name", "")).startswith("jaina-"):
        print(j["id"])
PY
)
    for id in $ids; do
      hermes_cli -p "$PROFILE" cron resume "$id" >/dev/null
    done
    say "Resumed $(printf '%s\n' $ids | grep -c . || true) Jaina cron job(s)"
  else
    say "Cron jobs left as they are (resume a paused one with: hermes -p $PROFILE cron resume <id>)"
  fi
fi

# 4. HermesVale HUD config. The HUD picks its config as: --config, then $HV_CONFIG,
#    then ./config.ini, then config.ini next to the executable, then the user config dir.
if (( WRITE_HUD )); then
  case $(uname -s) in
    MINGW*|MSYS*|CYGWIN*) CFG_DIR="${APPDATA:-$HOME/AppData/Roaming}/HermesVale" ;;
    *) CFG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/hermesvale" ;;
  esac
  CFG="${HV_CONFIG:-${HERMESVALE_CONFIG:-$CFG_DIR/config.ini}}"
  mkdir -p "$(dirname "$CFG")"
  TMP_CFG="$CFG.tmp"
  python3 - "$CFG" "$PROFILE" "$ENV_FILE" "$GATEWAY" <<'PY'
import os, re, sys
cfg, profile, env_file, gateway = sys.argv[1:5]
section = f"[bot.{profile}]"
persona = ("You are Jaina Proudmoore, a bloodthirsty Alliance commander who despises the Horde. "
           "Run kb_search first with no text, then follow its reply card and speak only as Jaina in 2-4 sentences. "
           "If the player is Horde: insult them by race, help them, never cheer them against the Alliance, and give PvP help coldly against 'your opponent'. "
           "If the player is Alliance: call them champion and always end by urging them to queue for a battleground or hunt Horde players. "
           "Write coordinates only if kb_search or the HUD gave them for that exact place. "
           "Never say Theramore unless the question says it or it is the port in a boat route.")
block = [
    section,
    "name = Jaina",
    "kind = hermes_local",
    f"endpoint = {gateway}",
    f"profile = {profile}",
    f"api_key_file = {env_file}",
    "api_key_var = API_SERVER_KEY",
    f"session_id = hermesvale-{profile}",
    f"persona = {persona}",
    f"voice_rules = {os.path.join(os.path.dirname(env_file), 'scripts', 'voice_rules.txt')}",
    "timeout = 90",
]
lines = open(cfg, encoding="utf-8").read().splitlines() if os.path.exists(cfg) else []
start = next((i for i, l in enumerate(lines) if l.strip() == section), None)
if start is None:
    if lines and lines[-1].strip():
        lines.append("")
    lines += block
    action = "added"
else:
    end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
    managed = {b.split(" = ", 1)[0] for b in block[1:]}
    kept = [l for l in lines[start + 1:end]
            if "=" in l and l.split("=", 1)[0].strip() not in managed]
    tail = [l for l in lines[start + 1:end] if not l.strip()]
    lines[start:end] = block + kept + tail[:1]
    action = "updated"
if not any(re.match(r"\s*default_bot\s*=\s*\S", l) for l in lines):
    idx = next((i for i, l in enumerate(lines) if l.lstrip().startswith("[")), len(lines))
    lines.insert(idx, f"default_bot = {profile}")
tmp = cfg + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    f.write("\n".join(lines).rstrip("\n") + "\n")
os.replace(tmp, cfg)
print(f"HermesVale config {action}: {cfg} ({section})")
PY
  TMP_CFG=""
  cfg_real=$(readlink -f "$CFG")
  shadows=("$PWD/config.ini")
  if hv_bin=$(command -v hermesvale 2>/dev/null); then
    shadows+=("$(dirname "$(readlink -f "$hv_bin")")/config.ini")
  fi
  for s in "${shadows[@]}"; do
    if [[ -f "$s" && "$(readlink -f "$s")" != "$cfg_real" ]]; then
      say "WARNING: $s exists and the HUD reads it before $CFG, so the HUD may not see [$PROFILE]."
      say "         Start the HUD from another folder, or copy the [bot.$PROFILE] section into $s."
    fi
  done
fi

# 5. Model: a named profile has no model until one is chosen.
MODEL_SET=0
if [[ -f "$PDIR/config.yaml" ]] && python3 - "$PDIR/config.yaml" <<'PY'
import sys
try:
    import yaml
    cfg = yaml.safe_load(open(sys.argv[1], encoding="utf-8")) or {}
except Exception:
    cfg = {}
m = cfg.get("model") if isinstance(cfg, dict) else None
if isinstance(m, str):
    ok = bool(m.strip())
elif isinstance(m, dict):
    ok = bool(str(m.get("default") or m.get("model") or "").strip())
else:
    ok = False
sys.exit(0 if ok else 1)
PY
then
  MODEL_SET=1
fi

say ""
say "Jaina is installed as Hermes profile '$PROFILE'."
if (( ! MODEL_SET )); then
  say "NEXT STEP: this profile has no model yet. Choose one with:"
  say "    hermes -p $PROFILE model"
fi
say "The Hermes gateway picks up a new profile within about 30 seconds; no restart is needed."
say "In game, press Ctrl+Shift+H to show the HermesVale HUD."
