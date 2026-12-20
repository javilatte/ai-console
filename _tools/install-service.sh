#!/usr/bin/env bash
# Installs AI Console as a user service on THIS computer: login, editor and folder together.
#
#   _tools/install-service.sh                          install and start (Linux: systemd --user; macOS: launchd)
#   _tools/install-service.sh --home ~/workspace            your folder (default: $AICONSOLE_HOME, else this one)
#   _tools/install-service.sh --public-host ai.example.com behind a tunnel on this computer (Cloudflare): Secure cookies
#   _tools/install-service.sh --port 4800              another port (default 4747)
#   _tools/install-service.sh --status                 is it running? where is it?
#   _tools/install-service.sh --uninstall              stop and remove the service (your data in _local/ stays)
#
# It listens on 127.0.0.1 only and keeps its users and keys in $OPTIMIA_PORTAL_DIR, else <folder>/_local/portal (never synced). It changes nothing
# outside those folders and the service file, and it never asks for or prints a password: you create your user yourself (portal-user.py).
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd -P)"
PORT=4747; ACTION=install; PUBLIC=""
HOME_DIR="${AICONSOLE_HOME:-$ROOT}"
while [ $# -gt 0 ]; do
  case "$1" in
    --port) PORT="${2:?--port needs a number}"; shift ;;
    --home) HOME_DIR="${2:?--home needs a folder}"; shift ;;
    --public-host) PUBLIC="${2:?--public-host needs a name}"; shift ;;
    --status) ACTION=status ;;
    --uninstall) ACTION=uninstall ;;
    -h|--help) sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "install-service: unknown option $1" >&2; exit 2 ;;
  esac
  shift
done
case "$PORT" in ''|*[!0-9]*) echo "install-service: the port must be a number" >&2; exit 2 ;; esac
case "$PUBLIC" in *[!A-Za-z0-9.,-]*) echo "install-service: --public-host takes host names only" >&2; exit 2 ;; esac
HOME_DIR="$(cd "$HOME_DIR" 2>/dev/null && pwd -P)" || { echo "install-service: the folder given with --home does not exist" >&2; exit 2; }
PORTAL_DIR="${OPTIMIA_PORTAL_DIR:-$HOME_DIR/_local/portal}"

OS="$(uname -s)"
UNIT_NAME="optimia-web.service"
UNIT_DIR="$HOME/.config/systemd/user"
PLIST="$HOME/Library/LaunchAgents/app.ai-console.plist"
LOG_DIR="$PORTAL_DIR"
URL="http://127.0.0.1:$PORT"

say() { printf '%s\n' "$*"; }
fail() { printf 'install-service: %s\n' "$*" >&2; exit 1; }

health() {
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    if command -v curl >/dev/null && [ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 "$URL/")" = "200" ]; then return 0; fi
    sleep 1
  done
  return 1
}

case "$ACTION" in
status)
  if [ "$OS" = Linux ]; then systemctl --user --no-pager status "$UNIT_NAME" | head -12 || true
  else launchctl list | grep -i ai-console || say "not loaded"; fi
  health && say "answering at $URL" || say "not answering at $URL"
  exit 0 ;;
uninstall)
  if [ "$OS" = Linux ]; then
    systemctl --user disable --now "$UNIT_NAME" 2>/dev/null || true
    rm -f "$UNIT_DIR/$UNIT_NAME"; systemctl --user daemon-reload
  else
    launchctl unload "$PLIST" 2>/dev/null || true; rm -f "$PLIST"
  fi
  say "Service removed. Your data in _local/ was not touched."
  exit 0 ;;
esac

# ---- install ----
PYTHON="$(command -v python3 || true)"; [ -n "$PYTHON" ] || fail "python3 not found"
"$PYTHON" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || fail "Python 3.11 or newer is needed"
command -v git >/dev/null || fail "git is not installed"
[ -f "$HOME_DIR/AGENTS.md" ] || fail "$HOME_DIR does not look like your folder (no AGENTS.md). Use --home"
git -C "$HOME_DIR" remote | grep -q . || say "note: $HOME_DIR has no Git remote: saves will stay on this computer"

ARGS="--port $PORT"
[ -n "$PUBLIC" ] && ARGS="$ARGS --public-host $PUBLIC --behind-proxy"
export AICONSOLE_HOME="$HOME_DIR" OPTIMIA_PORTAL_DIR="$PORTAL_DIR"

# a user must exist before the first visit; you type the password, never this script
if ! "$PYTHON" -I -c "import sys; sys.path.insert(0, '$ROOT/_web'); import auth, os, pathlib; sys.exit(0 if auth.Users(pathlib.Path(os.environ['OPTIMIA_PORTAL_DIR'])).any() else 1)"; then
  if [ -t 0 ]; then
    say "There is no user yet. Creating yours now (you type the password and scan the code):"
    "$PYTHON" -I _tools/portal-user.py add "${USER:-owner}" || fail "no user was created"
  else
    say "note: there is no user yet. Run:  python3 -I _tools/portal-user.py add <user>"
  fi
fi

mkdir -p "$LOG_DIR"
if [ "$OS" = Linux ]; then
  command -v systemctl >/dev/null || fail "systemd is not available here"
  mkdir -p "$UNIT_DIR"
  sed -e "s|__ROOT__|$ROOT|g" -e "s|__PYTHON__|$PYTHON|g" -e "s|__ARGS__|$ARGS|g" -e "s|__HOME__|$HOME_DIR|g" -e "s|__PORTAL__|$PORTAL_DIR|g" _sync/optimia-web.service > "$UNIT_DIR/$UNIT_NAME"
  systemctl --user daemon-reload
  systemctl --user enable "$UNIT_NAME" >/dev/null 2>&1
  systemctl --user restart "$UNIT_NAME"
  if command -v loginctl >/dev/null && ! loginctl show-user "$USER" -p Linger 2>/dev/null | grep -q yes; then
    loginctl enable-linger "$USER" 2>/dev/null || say "note: to keep it running with nobody logged in, run:  sudo loginctl enable-linger $USER"
  fi
else
  mkdir -p "$(dirname "$PLIST")"
  cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>app.ai-console</string>
  <key>ProgramArguments</key><array><string>$PYTHON</string><string>-I</string><string>-u</string><string>$ROOT/_web/server.py</string>$(for a in $ARGS; do printf '<string>%s</string>' "$a"; done)</array>
  <key>WorkingDirectory</key><string>$ROOT</string>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$HOME/.local/bin</string><key>AICONSOLE_HOME</key><string>$HOME_DIR</string><key>OPTIMIA_PORTAL_DIR</key><string>$PORTAL_DIR</string></dict>
  <key>RunAtLoad</key><true/><key>KeepAlive</key><true/>
  <key>AbandonProcessGroup</key><true/>
  <key>StandardOutPath</key><string>$LOG_DIR/service.log</string><key>StandardErrorPath</key><string>$LOG_DIR/service.log</string>
</dict></plist>
PL
  launchctl unload "$PLIST" 2>/dev/null || true
  launchctl load "$PLIST"
fi

if health; then
  say "AI Console is running at $URL (folder: $HOME_DIR)"
  [ -n "$PUBLIC" ] && say "  Through the tunnel: https://${PUBLIC%%,*}/" || say "  Open it in the browser."
  [ "$OS" = Linux ] && say "  Logs: journalctl --user -u $UNIT_NAME -f" || say "  Logs: $LOG_DIR/service.log"
  say "  Update later: git pull, then re-run this script."
else
  fail "it did not answer at $URL. Look at the log: $([ "$OS" = Linux ] && echo "journalctl --user -u $UNIT_NAME -n 30" || echo "$LOG_DIR/service.log")"
fi
