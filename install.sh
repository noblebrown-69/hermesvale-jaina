#!/usr/bin/env bash
# Install the Jaina Hermes profile distribution and wire it to the HermesVale HUD.
#
#   ./install.sh                 install or update profile "jaina"
#   ./install.sh --name NAME     use another profile name
#   ./install.sh --source DIR    install from a local checkout instead of GitHub
#   ./install.sh --no-hud        skip writing the HermesVale config
#
# Safe to re-run: an existing key is kept, an existing HUD config is merged, not replaced.
set -euo pipefail

REPO_URL="https://github.com/noblebrown-69/hermesvale-jaina"
PROFILE="jaina"
SOURCE=""
WRITE_HUD=1
GATEWAY="http://127.0.0.1:8642"

while (( $# )); do
  case $1 in
    --name) PROFILE=${2:?--name needs a value}; shift 2 ;;
    --source) SOURCE=${2:?--source needs a value}; shift 2 ;;
    --no-hud) WRITE_HUD=0; shift ;;
    -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
    *) echo "install.sh: unknown option: $1" >&2; exit 2 ;;
  esac
done

say() { printf '%s\n' "$*"; }
die() { printf 'install.sh: %s\n' "$*" >&2; exit 1; }

# Hermes root: HERMES_HOME if set (it may point at the root or at a profile), else ~/.hermes.
ROOT=${HERMES_HOME:-$HOME/.hermes}
if [[ $ROOT == */profiles/* ]]; then ROOT=${ROOT%%/profiles/*}; fi
PDIR="$ROOT/profiles/$PROFILE"

HERMES=""
for c in hermes "$HOME/.local/bin/hermes"; do
  if command -v "$c" >/dev/null 2>&1; then HERMES=$c; break; fi
done
[[ -n $HERMES ]] || die "hermes not found on PATH or in ~/.local/bin"
command -v openssl >/dev/null 2>&1 || die "openssl is required to generate the API key"
command -v python3 >/dev/null 2>&1 || die "python3 is required to edit the HUD config"

hermes_cli() { env -u LD_LIBRARY_PATH "$HERMES" "$@"; }

if [[ -z $SOURCE ]]; then
  here=$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)
  if [[ -n $here && -f $here/distribution.yaml ]]; then SOURCE=$here; else SOURCE=$REPO_URL; fi
fi

# 1. Install or update the profile.
if [[ -d $PDIR && -f $PDIR/distribution.yaml ]]; then
  say "Updating existing profile '$PROFILE' (config.yaml, memories and .env are kept)"
  hermes_cli profile update "$PROFILE" -y >/dev/null
elif [[ -d $PDIR ]]; then
  die "profile '$PROFILE' already exists at $PDIR but was not installed from this distribution; refusing to overwrite it (use --name)"
else
  say "Installing profile '$PROFILE' from $SOURCE"
  hermes_cli profile install "$SOURCE" --name "$PROFILE" -y >/dev/null
fi
[[ -f $PDIR/distribution.yaml ]] || die "install did not produce $PDIR/distribution.yaml"

# 2. API key: generate once, straight into the profile's .env, never printed.
ENV_FILE="$PDIR/.env"
umask 077
touch "$ENV_FILE"
chmod 600 "$ENV_FILE"
if grep -Eq '^[[:space:]]*API_SERVER_KEY=[^[:space:]]' "$ENV_FILE"; then
  say "API_SERVER_KEY already set in $ENV_FILE (kept)"
else
  tmp=$(mktemp "$PDIR/.env.XXXXXX")
  grep -Ev '^[[:space:]]*API_SERVER_KEY=' "$ENV_FILE" > "$tmp" || true
  if [[ -s $tmp && -n $(tail -c1 "$tmp") ]]; then printf '\n' >> "$tmp"; fi
  printf 'API_SERVER_KEY=%s\n' "$(openssl rand -hex 32)" >> "$tmp"
  chmod 600 "$tmp"
  mv "$tmp" "$ENV_FILE"
  say "API_SERVER_KEY generated in $ENV_FILE (mode 600)"
fi
chmod 600 "$ENV_FILE"

# 3. Resume the shipped cron jobs (distributions install them paused).
JOBS="$PDIR/cron/jobs.json"
if [[ -f $JOBS ]]; then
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
fi

# 4. HermesVale HUD config.
if (( WRITE_HUD )); then
  case $(uname -s) in
    MINGW*|MSYS*|CYGWIN*) CFG_DIR="${APPDATA:-$HOME/AppData/Roaming}/HermesVale" ;;
    *) CFG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/hermesvale" ;;
  esac
  CFG="${HERMESVALE_CONFIG:-$CFG_DIR/config.ini}"
  mkdir -p "$(dirname "$CFG")"
  python3 - "$CFG" "$PROFILE" "$ENV_FILE" "$GATEWAY" <<'PY'
import os, re, sys
cfg, profile, env_file, gateway = sys.argv[1:5]
section = f"[bot.{profile}]"
block = [
    section,
    "name = Jaina",
    "kind = hermes_local",
    f"endpoint = {gateway}",
    f"profile = {profile}",
    f"api_key_file = {env_file}",
    "api_key_var = API_SERVER_KEY",
    f"session_id = hermesvale-{profile}",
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
fi

say ""
say "Jaina is installed as Hermes profile '$PROFILE'."
say "The Hermes gateway picks up a new profile within about 30 seconds; no restart is needed."
say "In game, press Ctrl+Shift+H to show the HermesVale HUD."
