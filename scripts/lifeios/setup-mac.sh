#!/bin/sh
# Life IOS — Mac-side setup for Steps 2d, 3 and 7 (files outside the git repos).
#
# Safe to re-run. It does NOT schedule anything: no launchd plists are created,
# copied, symlinked or loaded, and life-ios-core/deploy.sh is not used.
#
#   sh scripts/lifeios/setup-mac.sh
#
# Expects the Life IOS root folder to hold both repos side by side:
#   <root>/shield          (this repo, branch lifeios)
#   <root>/life-ios-core   (branch main, with the local tier from PR #1)
# <root> defaults to the folder that contains this repo; override with LIFEIOS=.
#
set -eu

LIFEIOS="${LIFEIOS:-$(cd "$(dirname "$0")/../../.." && pwd)}"
SHIELD_REPO="$LIFEIOS/shield"
CORE_REPO="$LIFEIOS/life-ios-core"
RUNTIME="$HOME/.life-ios"
SYS="$HOME/Dropbox/_SYSTEM"
COS_CONFIG="$SYS/Config/cos-config.json"

for d in "$SHIELD_REPO" "$CORE_REPO"; do
  [ -d "$d/.git" ] || { echo "Missing git repo: $d" >&2; exit 1; }
done
grep -q '"local_inference"' "$CORE_REPO/config/cos-config.json" || {
  echo "life-ios-core has no local_inference block in config/cos-config.json: run git switch main && git pull in it." >&2
  exit 1
}
[ -f "$SHIELD_REPO/src/shield/lifeios/__init__.py" ] || {
  echo "shield is not on branch lifeios (src/shield/lifeios missing)." >&2
  exit 1
}

echo "==> Runtime folders (private, not synced): $RUNTIME"
mkdir -p "$RUNTIME/shield" "$RUNTIME/bin"
chmod 700 "$RUNTIME" "$RUNTIME/shield"

echo "==> Launcher: $LIFEIOS/bin/lshield"
mkdir -p "$LIFEIOS/bin"
cat > "$LIFEIOS/bin/lshield" <<EOF
#!/bin/sh
# Life IOS copy of SHIELD. Keeps its own state, separate from ~/.shield.
export SHIELD_HOME="\$HOME/.life-ios/shield"
export LIFEIOS_COS_CONFIG="\$HOME/Dropbox/_SYSTEM/Config/cos-config.json"
# One records database (passports, visas...), shared with your everyday SHIELD.
export SHIELD_RECORDS_DIR="\$HOME/.shield/records"
cd "$SHIELD_REPO" && exec uv run shield "\$@"
EOF
chmod +x "$LIFEIOS/bin/lshield"

echo "==> Step 3: Life IOS config → $SYS/Config"
mkdir -p "$SYS/Config" "$SYS/Scripts" "$HOME/Obsidian/LifeIOS/Inbox"
cp "$CORE_REPO"/config/*.json "$SYS/Config/"

echo "==> Step 7: shared modules → $SYS/Scripts (copied only; nothing scheduled)"
cp "$CORE_REPO/scripts/_llm.py" "$CORE_REPO/scripts/_lifeios_common.py" "$SYS/Scripts/"

SECRETS="$RUNTIME/secrets.env"
if [ ! -f "$SECRETS" ]; then
  cp "$CORE_REPO/config/secrets.env.example" "$SECRETS"
  echo "==> Seeded $SECRETS"
fi
chmod 600 "$SECRETS"

# Copy the SHIELD API key into secrets.env once it exists (after
# `lshield auth create-key`). The value is never printed.
TOML="$RUNTIME/shield/config.toml"
if grep -q '^export LIFEIOS_SHIELD_KEY=' "$SECRETS"; then
  echo "==> LIFEIOS_SHIELD_KEY already in $SECRETS"
elif [ -f "$TOML" ]; then
  KEY=$(awk '/^\[server\.auth\]/{f=1;next} /^\[/{f=0} f && /^api_key *=/{sub(/^api_key *= *"/,"");sub(/".*$/,"");print;exit}' "$TOML")
  if [ -n "$KEY" ]; then
    printf '\nexport LIFEIOS_SHIELD_KEY="%s"\n' "$KEY" >> "$SECRETS"
    echo "==> Added LIFEIOS_SHIELD_KEY to $SECRETS"
  else
    echo "!! No [server.auth] api_key in $TOML yet: run 'lshield auth create-key', then re-run this script."
  fi
else
  echo "!! $TOML not found yet: run 'lshield init' and 'lshield auth create-key', then re-run this script."
fi

echo "==> Done. Nothing was added to ~/Library/LaunchAgents."
