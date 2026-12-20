#!/usr/bin/env bash
# Decky LLM installer.
#
# Run it in Desktop Mode, in a terminal (Konsole):
#
#   curl -fsSL https://raw.githubusercontent.com/tetractius/Decky-LLM/main/install.sh | bash
#
# It downloads the latest release, installs it into Decky Loader, and offers to
# set up your AI provider -- so you can paste an API key here instead of typing
# it with a gamepad. Run it again to update. Options:
#
#   --version vX.Y.Z   install that release instead of the latest
#   --zip PATH         install from a local decky-llm.zip (no download)
#   --no-setup         skip the provider questions
#   --uninstall        remove the plugin (add --purge to also delete settings
#                      and API keys)
#
# Non-interactive setup, e.g. for scripting:
#   DECKY_LLM_PROVIDER=anthropic|openai|llamacpp|ollama|local
#   DECKY_LLM_API_KEY=...  DECKY_LLM_URL=...  DECKY_LLM_MODEL=...

set -euo pipefail

REPO="tetractius/Decky-LLM"
PLUGIN="decky-llm"

# Overridable so the script can be tested off-device.
DECKY_HOME="${DECKY_HOME:-$HOME/homebrew}"
SUDO="${SUDO-sudo}"
SYSTEMCTL="${SYSTEMCTL:-systemctl}"
CURL="${CURL:-curl}"

PLUGIN_DIR="$DECKY_HOME/plugins/$PLUGIN"
SETTINGS_DIR="$DECKY_HOME/settings/$PLUGIN"
DATA_DIR="$DECKY_HOME/data/$PLUGIN"

version="latest"
zip_path=""
do_setup=1
uninstall=0
purge=0

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
ok() { printf '  \033[32m✓\033[0m %s\n' "$*"; }
warn() { printf '  \033[33m!\033[0m %s\n' "$*" >&2; }
die() { printf '\n\033[31mError:\033[0m %s\n' "$*" >&2; exit 1; }

usage() { sed -n '2,23p' "$0" | sed 's/^# \{0,1\}//'; }

while [ $# -gt 0 ]; do
  case "$1" in
    --version) version="${2:?--version needs a tag, e.g. v0.2.0}"; shift 2 ;;
    --zip) zip_path="${2:?--zip needs a path}"; shift 2 ;;
    --no-setup) do_setup=0; shift ;;
    --uninstall) uninstall=1; shift ;;
    --purge) purge=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "Unknown option: $1 (try --help)" ;;
  esac
done

# -- checks ------------------------------------------------------------------

if [ "$(id -u)" -eq 0 ] && [ -z "${DECKY_LLM_ALLOW_ROOT:-}" ]; then
  die "Run this as your normal user, not with sudo. It asks for your password when it needs it."
fi

command -v python3 >/dev/null || die "python3 is needed and was not found."

if [ ! -d "$DECKY_HOME/plugins" ]; then
  cat >&2 <<EOF

Decky Loader does not seem to be installed ($DECKY_HOME/plugins is missing).
Install it first, then run this again:
  - Steam Deck / SteamOS: https://decky.xyz
  - Bazzite (e.g. ROG Ally): ujust install-decky
EOF
  exit 1
fi

restart_decky() {
  if $SUDO $SYSTEMCTL restart plugin_loader 2>/dev/null; then
    ok "Restarted Decky Loader"
  else
    warn "Could not restart Decky Loader. Reboot, or run: sudo systemctl restart plugin_loader"
  fi
}

need_sudo() {
  [ -z "$SUDO" ] && return 0
  if ! $SUDO -n true 2>/dev/null; then
    echo
    echo "Installing into Decky needs administrator rights."
    echo "(On a Steam Deck with no password yet: run 'passwd' first, then rerun this.)"
    $SUDO -v || die "Could not get administrator rights."
  fi
}

# -- uninstall ---------------------------------------------------------------

if [ "$uninstall" -eq 1 ]; then
  bold "Uninstalling Decky LLM"
  need_sudo
  $SUDO rm -rf "$PLUGIN_DIR" "$DATA_DIR"
  ok "Removed the plugin"
  if [ "$purge" -eq 1 ]; then
    $SUDO rm -rf "$SETTINGS_DIR"
    ok "Removed settings and API keys"
  else
    echo "  Settings and API keys kept in $SETTINGS_DIR (use --purge to delete them)."
  fi
  restart_decky
  exit 0
fi

# -- download and check ------------------------------------------------------

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

bold "Installing Decky LLM"

if [ -n "$zip_path" ]; then
  [ -f "$zip_path" ] || die "No such file: $zip_path"
  cp "$zip_path" "$tmp/$PLUGIN.zip"
  ok "Using $zip_path"
else
  if [ "$version" = "latest" ]; then
    url="https://github.com/$REPO/releases/latest/download/$PLUGIN.zip"
  else
    url="https://github.com/$REPO/releases/download/$version/$PLUGIN.zip"
  fi
  $CURL -fsSL --retry 3 -o "$tmp/$PLUGIN.zip" "$url" \
    || die "Download failed: $url
Check your connection, or download decky-llm.zip from
https://github.com/$REPO/releases and run: bash install.sh --zip decky-llm.zip"
  ok "Downloaded $version release"
fi

# Unpack with Python's zipfile: `unzip` is not on every SteamOS image.
python3 - "$tmp/$PLUGIN.zip" "$tmp/unpacked" "$PLUGIN" <<'PY' || die "That file is not a Decky LLM plugin ZIP."
import json, sys, zipfile
archive, dest, plugin = sys.argv[1:4]
with zipfile.ZipFile(archive) as zf:
    names = zf.namelist()
    if f"{plugin}/plugin.json" not in names or f"{plugin}/main.py" not in names:
        sys.exit(1)
    for name in names:  # refuse absolute paths and ../ escapes
        if name.startswith("/") or ".." in name.split("/"):
            sys.exit(1)
    zf.extractall(dest)
with open(f"{dest}/{plugin}/package.json") as fh:
    print(json.load(fh).get("version", "?"), file=open(f"{dest}/VERSION", "w"))
PY
new_version="$(cat "$tmp/unpacked/VERSION" 2>/dev/null || echo '?')"

# -- install -----------------------------------------------------------------

need_sudo
$SUDO rm -rf "$PLUGIN_DIR"
$SUDO cp -r "$tmp/unpacked/$PLUGIN" "$PLUGIN_DIR"
ok "Installed version $new_version to $PLUGIN_DIR"

# -- provider setup ----------------------------------------------------------

# Prompts read from the terminal, not stdin: under `curl | bash`, stdin is the
# script itself.
tty_ok=0
if { exec 3</dev/tty; } 2>/dev/null; then tty_ok=1; fi

ask() {  # ask VAR "Prompt" [secret]
  local __var="$1" __prompt="$2" __secret="${3:-}" __reply=""
  if [ "$__secret" = "secret" ]; then
    read -r -s -p "$__prompt" __reply <&3 || true
    echo
  else
    read -r -p "$__prompt" __reply <&3 || true
  fi
  printf -v "$__var" '%s' "$__reply"
}

provider="${DECKY_LLM_PROVIDER:-}"
api_key="${DECKY_LLM_API_KEY:-}"
base_url="${DECKY_LLM_URL:-}"
model="${DECKY_LLM_MODEL:-}"

if [ "$do_setup" -eq 1 ] && [ -z "$provider" ] && [ "$tty_ok" -eq 1 ]; then
  echo
  bold "Which AI should answer your questions?"
  echo "  1) Claude (Anthropic)  - API key from https://console.anthropic.com"
  echo "  2) OpenAI              - API key from https://platform.openai.com"
  echo "  3) llama.cpp server    - llama-server on your network"
  echo "  4) Ollama server       - Ollama on your network"
  echo "  5) This handheld       - a small vision model running on the device"
  echo "                           itself; free, no account (needs podman)"
  echo "  6) Skip - I'll set it up in the plugin's Settings"
  ask choice "Choose 1-6 [1]: "
  case "${choice:-1}" in
    1) provider="anthropic" ;;
    2) provider="openai" ;;
    3) provider="llamacpp" ;;
    4) provider="ollama" ;;
    5) provider="local" ;;
    *) provider="" ;;
  esac

  case "$provider" in
    anthropic|openai)
      ask api_key "Paste your API key (input hidden, Enter to skip): " secret ;;
    llamacpp)
      ask base_url "llama-server URL, e.g. http://192.168.1.10:8080: "
      ask api_key "API key, only if started with --api-key (Enter to skip): " secret ;;
    ollama)
      ask base_url "Ollama URL, e.g. http://192.168.1.10:11434: "
      ask model "Vision model to use [llama3.2-vision]: " ;;
  esac
fi

check_connection() {
  # Read-only request to prove the key / server works. Headers go through
  # stdin so the key never appears in the process list.
  local code=""
  case "$provider" in
    anthropic)
      [ -n "$api_key" ] || return 0
      code="$(printf 'x-api-key: %s\nanthropic-version: 2023-06-01\n' "$api_key" \
        | $CURL -s -o /dev/null -w '%{http_code}' -H @- https://api.anthropic.com/v1/models || true)" ;;
    openai)
      [ -n "$api_key" ] || return 0
      code="$(printf 'Authorization: Bearer %s\n' "$api_key" \
        | $CURL -s -o /dev/null -w '%{http_code}' -H @- https://api.openai.com/v1/models || true)" ;;
    llamacpp)
      [ -n "$base_url" ] || return 0
      code="$($CURL -s -o /dev/null -w '%{http_code}' --max-time 5 "${base_url%/}/health" || true)" ;;
    ollama)
      [ -n "$base_url" ] || return 0
      code="$($CURL -s -o /dev/null -w '%{http_code}' --max-time 5 "${base_url%/}/api/tags" || true)" ;;
    local)
      if command -v "${PODMAN:-podman}" >/dev/null; then
        ok "podman found. In the plugin: Settings -> Start, to download the model (a few GB, once)"
      else
        warn "podman was not found, so the on-device model cannot run here. Pick another provider in the plugin's Settings."
      fi
      return 0 ;;
  esac
  case "$code" in
    200) ok "Connection works" ;;
    401|403) warn "The key was not accepted (HTTP $code). You can fix it later in the plugin's Settings." ;;
    000|"")
      case "$provider" in
        anthropic|openai) warn "Could not reach $provider. Check the internet connection; the key is saved either way." ;;
        *) warn "Could not reach $base_url. Check the address, and that the server listens on the network (not only on localhost)." ;;
      esac ;;
    *) warn "Unexpected answer (HTTP $code). You can check it later with Test provider in the plugin." ;;
  esac
}

if [ -n "$provider" ]; then
  # Write only what was given; the plugin fills in every other default.
  # The key reaches Python through stdin (printf is a shell builtin), so it
  # never appears in the process list, and lands in a file only we can read.
  ( umask 077
    printf '%s' "$api_key" | python3 -c '
import json, sys
json.dump(
    {"provider": sys.argv[1], "base_url": sys.argv[2], "model": sys.argv[3],
     "api_key": sys.stdin.read()},
    open(sys.argv[4], "w"),
)' "$provider" "$base_url" "$model" "$tmp/setup.json" )

  # The settings folder may be root-owned on some installs; write through
  # sudo then, and hand it back to this user, who the plugin runs as.
  writer=(python3)
  if ! { mkdir -p "$SETTINGS_DIR" 2>/dev/null && [ -w "$SETTINGS_DIR" ]; }; then
    $SUDO mkdir -p "$SETTINGS_DIR"
    writer=($SUDO python3)
  fi
  "${writer[@]}" - "$SETTINGS_DIR" "$tmp/setup.json" <<'PY'
import json, os, sys, tempfile

settings_dir, setup_path = sys.argv[1], sys.argv[2]
with open(setup_path) as fh:
    setup = json.load(fh)

path = os.path.join(settings_dir, "settings.json")
try:
    with open(path) as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        data = {}
except (OSError, ValueError):
    data = {}

provider = setup["provider"]
data["provider"] = provider
section = data.setdefault(provider, {})
if setup["api_key"]:
    section["api_key"] = setup["api_key"]
if setup["base_url"]:
    section["base_url"] = setup["base_url"]
if setup["model"]:
    section["models"] = {tier: setup["model"] for tier in ("fast", "balanced", "best")}
    section.pop("model", None)

os.chmod(settings_dir, 0o700)
fd, tmp = tempfile.mkstemp(dir=settings_dir, prefix=".settings-")
with os.fdopen(fd, "w") as fh:
    json.dump(data, fh, indent=2, sort_keys=True)
os.chmod(tmp, 0o600)
os.replace(tmp, path)
PY
  if [ "${writer[0]}" != python3 ]; then
    $SUDO chown -R "$(id -u):$(id -g)" "$SETTINGS_DIR"
  fi
  ok "Saved $provider settings"
  check_connection
fi

restart_decky

echo
bold "Done."
echo "Back in Game Mode: press ··· (Quick Access), open the plug icon, then Decky LLM."
if [ -z "$provider" ]; then
  echo "Open Settings in the plugin to pick a provider and add your API key."
fi
echo "Tap a quick question, or capture the screen and type your own."
