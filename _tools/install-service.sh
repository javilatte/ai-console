#!/usr/bin/env bash
# Installs AI Console as a user service on THIS computer (one machine: editor, login, consoles and files together).
# Meant for the work computer. Home uses a portal and a runner instead (see _sync/despliegue.md).
#
#   _tools/install-service.sh                 install and start (Linux: systemd --user; macOS: launchd)
#   _tools/install-service.sh --no-sandbox    consoles without isolation: they run as you and see your whole home.
#                                             Only when bwrap (bubblewrap) cannot be installed.
#   _tools/install-service.sh --port 4800     another port (default 4747)
#   _tools/install-service.sh --status        is it running? where is it?
#   _tools/install-service.sh --uninstall     stop and remove the service (your data in _local/ stays)
#
# It listens on 127.0.0.1 only, keeps its users and keys in _local/portal (never synced), and sends notifications
# without naming your consoles or tasks. It changes nothing outside this folder and the service file, and it never
# asks for or prints a password: you create your user yourself (portal-user.py).
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd -P)"
PORT=4747; SANDBOX=1; ACTION=install
while [ $# -gt 0 ]; do
  case "$1" in
    --no-sandbox) SANDBOX=0 ;;
    --port) PORT="${2:?--port needs a number}"; shift ;;
    --status) ACTION=status ;;
    --uninstall) ACTION=uninstall ;;
    -h|--help) sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "install-service: unknown option $1" >&2; exit 2 ;;
  esac
  shift
done
case "$PORT" in ''|*[!0-9]*) echo "install-service: the port must be a number" >&2; exit 2 ;; esac

OS="$(uname -s)"
UNIT_NAME="optimia-web.service"
UNIT_DIR="$HOME/.config/systemd/user"
PLIST="$HOME/Library/LaunchAgents/app.ai-console.plist"
LOG_DIR="$ROOT/_local/portal"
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
  say "Service removed. Open consoles keep running in tmux until you close them. Your data in _local/ was not touched."
  exit 0 ;;
esac

# ---- install ----
PYTHON="$(command -v python3 || true)"; [ -n "$PYTHON" ] || fail "python3 not found"
"$PYTHON" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || fail "Python 3.11 or newer is needed"
command -v tmux >/dev/null || fail "tmux is not installed (Linux: sudo apt install tmux; macOS: brew install tmux)"
command -v claude >/dev/null || say "note: claude is not on the PATH of this shell; consoles need it. Install Claude Code before opening one."
if [ "$SANDBOX" = 1 ] && [ "$OS" = Linux ]; then
  command -v bwrap >/dev/null || fail "bwrap is missing: install bubblewrap (sudo apt install bubblewrap), or accept running consoles as yourself with --no-sandbox"
fi
if [ "$SANDBOX" = 1 ] && [ "$OS" != Linux ]; then
  say "note: bwrap only exists on Linux, so on this system the consoles need --no-sandbox. Installing with it."; SANDBOX=0
fi
[ -f "$ROOT/_local/rutas.toml" ] || say "note: _local/rutas.toml does not exist yet (where each project is on this computer): cp _sync/rutas.example.toml _local/rutas.toml and edit it"
"$PYTHON" -c 'import cryptography' 2>/dev/null || say "note: python3-cryptography is not installed, so phone/desktop notifications stay off (everything else works)"

ARGS="--role both --port $PORT --generic-notifications"
[ "$SANDBOX" = 1 ] || ARGS="$ARGS --no-sandbox"

# a user must exist before the first visit; you type the password, never this script
if ! "$PYTHON" -I -c "import sys; sys.path.insert(0, '$ROOT/_web'); import auth, os, pathlib; sys.exit(0 if auth.Users(pathlib.Path(os.environ.get('OPTIMIA_PORTAL_DIR') or '$ROOT/_local/portal')).any() else 1)"; then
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
  sed -e "s|__ROOT__|$ROOT|g" -e "s|__PYTHON__|$PYTHON|g" -e "s|__ARGS__|$ARGS|g" _sync/optimia-web.service > "$UNIT_DIR/$UNIT_NAME"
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
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$HOME/.local/bin</string></dict>
  <key>RunAtLoad</key><true/><key>KeepAlive</key><true/>
  <key>AbandonProcessGroup</key><true/>
  <key>StandardOutPath</key><string>$LOG_DIR/service.log</string><key>StandardErrorPath</key><string>$LOG_DIR/service.log</string>
</dict></plist>
PL
  launchctl unload "$PLIST" 2>/dev/null || true
  launchctl load "$PLIST"
fi

if health; then
  say "AI Console is running at $URL"
  say "  Open it in the browser; to use it as an app, use the browser menu: Install app (or the 'Avisos y app' entry inside)."
  [ "$OS" = Linux ] && say "  Logs: journalctl --user -u $UNIT_NAME -f" || say "  Logs: $LOG_DIR/service.log"
  say "  Update later: git pull, then re-run this script. Open consoles survive the restart."
else
  fail "it did not answer at $URL. Look at the log: $([ "$OS" = Linux ] && echo "journalctl --user -u $UNIT_NAME -n 30" || echo "$LOG_DIR/service.log")"
fi
