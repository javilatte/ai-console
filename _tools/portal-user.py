#!/usr/bin/env python3
"""Manage the users of the Optimia portal on THIS computer. Run it yourself: you type the password.

    python3 -I _tools/portal-user.py add <user>        create a user (password, TOTP, recovery codes)
    python3 -I _tools/portal-user.py passwd <user>     change the password (open sessions end)
    python3 -I _tools/portal-user.py reset-totp <user> new TOTP secret and new recovery codes
    python3 -I _tools/portal-user.py remove <user>
    python3 -I _tools/portal-user.py list
    python3 -I _tools/portal-user.py log [N]           last N lines of the access log

The data folder is _local/portal (or $OPTIMIA_PORTAL_DIR). Every instance has its own: the home server
and a work computer never share users. Passwords are never taken from arguments or the environment.
"""
import getpass
import os
import sys
import time
from pathlib import Path

ROOT = Path(os.environ.get("AICONSOLE_HOME") or Path(__file__).resolve().parent.parent).resolve()  # the owner's folder
sys.path.insert(0, str(ROOT / "_web"))
import auth  # noqa: E402

FOLDER = Path(os.environ.get("OPTIMIA_PORTAL_DIR") or ROOT / "_local" / "portal")


def ask_password(confirm=True):
    pw = getpass.getpass("Password (min 12 characters): ")
    if confirm and getpass.getpass("Again: ") != pw:
        raise SystemExit("The two passwords differ.")
    problem = auth.check_password_strength(pw)
    if problem:
        raise SystemExit(f"Password refused: {problem}.")
    return pw


def show_enrolment(user, secret, codes):
    print("\nAdd this account to your authenticator app (Aegis, 2FAS, Google Authenticator...):")
    print(f"  secret : {secret}")
    print(f"  link   : {auth.otpauth_uri(user, secret)}")
    print("\nRecovery codes. Each works once, instead of the 6-digit code. Keep them somewhere safe; they are not shown again:")
    for c in codes:
        print(f"  {c}")
    while True:
        code = input("\nType the current 6-digit code from the app to confirm it works: ")
        if auth.verify_totp(secret, code, 0):
            print("Confirmed.")
            return
        print("That code is wrong. Check the time on this computer and the app, and try again (Ctrl+C to stop).")


def main(argv):
    if not argv or argv[0] not in ("add", "passwd", "reset-totp", "remove", "list", "log"):
        print(__doc__)
        return 2
    users = auth.Users(FOLDER)
    cmd = argv[0]
    if cmd == "list":
        for n in users.names():
            print(n, f"(recovery codes left: {users.recovery_left(n)})")
        return 0
    if cmd == "log":
        log = FOLDER / "acceso.log"
        n = int(argv[1]) if len(argv) > 1 else 30
        print("\n".join(log.read_text().splitlines()[-n:]) if log.exists() else "(empty)")
        return 0
    if len(argv) < 2:
        print("give a user name")
        return 2
    user = argv[1].strip().lower()
    if cmd == "add":
        if users.get(user):
            raise SystemExit(f"{user} already exists. Use passwd or reset-totp.")
        pw = ask_password()
        secret, codes = users.create(user, pw)
        show_enrolment(user, secret, codes)
        auth.AuditLog(FOLDER).write("user_created", user)
    elif cmd == "passwd":
        if not users.get(user):
            raise SystemExit("no such user")
        users.set_password(user, ask_password())
        auth.AuditLog(FOLDER).write("password_changed", user)
        print("Done. Sessions that were open have ended.")
    elif cmd == "reset-totp":
        if not users.get(user):
            raise SystemExit("no such user")
        secret, codes = users.reset_totp(user)
        show_enrolment(user, secret, codes)
        auth.AuditLog(FOLDER).write("totp_reset", user)
    elif cmd == "remove":
        if input(f"Remove {user}? type the name to confirm: ").strip() != user:
            raise SystemExit("Not confirmed.")
        users.remove(user)
        auth.AuditLog(FOLDER).write("user_removed", user)
        print("Removed. Its sessions have ended.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (KeyboardInterrupt, EOFError):
        print("\nStopped.")
        sys.exit(130)
