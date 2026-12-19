#!/usr/bin/env python3
"""Check that a computer is ready for its role, before you start the services. Changes nothing, prints no secrets.

    python3 -I _tools/preflight.py runner     runner-host: the folder and its Git copy
    python3 -I _tools/preflight.py portal     portal-host: login and web page
    python3 -I _tools/preflight.py work       one computer, localhost (the work computer)
"""
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "_web"))
import layers  # noqa: E402
import link  # noqa: E402

results = []


def check(ok, what, fix=""):
    results.append(ok)
    print(("  ok   " if ok else "  FAIL ") + what + ("" if ok else f"\n         -> {fix}"))


def warn(what, note):
    print(f"  note {what}\n         -> {note}")


def have(cmd):
    return shutil.which(cmd) is not None


def key_ok(path, who):
    try:
        link.load_key(str(path))
        check(True, f"key file {path}")
    except (OSError, link.LinkError) as e:
        check(False, f"key file {path}: {e}", who)


def python_ok():
    check(sys.version_info >= (3, 11), f"Python {sys.version_info.major}.{sys.version_info.minor} (needs 3.11 or newer)", "install a newer python3")


def tailscale_ip():
    if not have("tailscale"):
        return None
    r = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True)
    return r.stdout.split()[0] if r.returncode == 0 and r.stdout.split() else None


def folder_ok():
    home = layers.home()
    check((home / "AGENTS.md").exists(), f"the folder is here ({home})", "set AICONSOLE_HOME to your folder (e.g. ~/Documents/Optimia)")
    check((home / ".git").exists(), "the folder is a Git repository", f"cd {home} && git init")
    r = subprocess.run(["git", "-C", str(home), "remote"], capture_output=True, text=True)
    if r.stdout.strip():
        print("  ok   the folder has a Git remote (saves are pushed)")
    else:
        warn("the folder has no Git remote", "saves stay on this computer until you add one (see _sync/apolo-remoto.md)")


def runner():
    print("RUNNER (this computer owns the folder and its Git copy)")
    python_ok()
    check(have("git"), "git installed", "sudo apt install git")
    folder_ok()
    key_ok(layers.home() / "_local" / "runner.key", "python3 -I _tools/runner-key.py  (then copy the file to portal-host yourself)")
    ip = tailscale_ip()
    check(bool(ip), f"Tailscale up ({ip})" if ip else "Tailscale up", "tailscale up")
    if have("loginctl"):
        r = subprocess.run(["loginctl", "show-user", os.environ.get("USER", ""), "-p", "Linger"], capture_output=True, text=True)
        check("yes" in r.stdout, "linger on (the runner keeps running with nobody logged in)", f"loginctl enable-linger {os.environ.get('USER', '$USER')}")
    unit = Path.home() / ".config" / "systemd" / "user" / "optimia-runner.service"
    check(unit.exists(), "service installed (optimia-runner.service)", f"mkdir -p {unit.parent} && cp _sync/optimia-runner.service {unit.parent}/ and edit the portal address")


def portal():
    print("PORTAL (this computer shows the web page and checks the login; it holds no files)")
    python_ok()
    check((ROOT / "_web" / "server.py").exists(), "the code is here (_web/)", "copy the _web/ folder to this computer")
    if have("claude"):
        warn("claude is installed here", "not needed on the portal; fewer things to steal if it is compromised")
    key_ok(ROOT / "_local" / "portal" / "runner.key", "copy the key file from runner-host to _local/portal/runner.key and chmod 600 it")
    ip = tailscale_ip()
    check(bool(ip), f"Tailscale up ({ip}): the runner connects to this address" if ip else "Tailscale up", "tailscale up")
    check(have("cloudflared"), "cloudflared installed", "install cloudflared and create the tunnel (see _sync/despliegue.md)")
    import auth  # noqa: E402
    folder = Path(os.environ.get("OPTIMIA_PORTAL_DIR") or ROOT / "_local" / "portal")
    check(auth.Users(folder).any(), f"a portal user exists in {folder}", "python3 -I _tools/portal-user.py add <user>")
    unit = Path.home() / ".config" / "systemd" / "user" / "optimia-portal.service"
    check(unit.exists(), "service installed (optimia-portal.service)", "cp _sync/optimia-portal.service ~/.config/systemd/user/ and edit the paths")


def work():
    print("ONE COMPUTER (login, editor and folder together, localhost:4747)")
    python_ok()
    check(have("git"), "git installed", "sudo apt install git")
    folder_ok()
    try:
        sock = socket.socket()
        sock.bind(("127.0.0.1", 4747))
        sock.close()
        check(True, "port 4747 is free")
    except OSError:
        warn("port 4747 is busy", "maybe the service is already running; fine if so")
    import auth  # noqa: E402
    folder = Path(os.environ.get("OPTIMIA_PORTAL_DIR") or ROOT / "_local" / "portal")
    check(auth.Users(folder).any(), "a user exists (their own, not synced with home)", "python3 -I _tools/portal-user.py add <user>")
    unit = Path.home() / ".config" / "systemd" / "user" / "optimia-web.service"
    if sys.platform.startswith("linux"):
        if unit.exists():
            print("  ok   service installed (optimia-web.service)")
        else:
            warn("service not installed yet", "run _tools/install-service.sh (it does everything: user, unit, start, check)")


def main(argv):
    roles = {"runner": runner, "portal": portal, "work": work}
    if len(argv) != 1 or argv[0] not in roles:
        print(__doc__)
        return 2
    roles[argv[0]]()
    print("\n" + ("Ready." if all(results) else f"{results.count(False)} thing(s) to fix before starting."))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
