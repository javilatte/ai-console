#!/usr/bin/env python3
"""Create the key that joins the portal (portal-host) and the runner (runner-host). The key is never printed.

    python3 -I _tools/runner-key.py [path]       default: _local/runner.key

Run it once, on runner-host. Then YOU copy the file to portal-host (scp, a USB stick, whatever you trust) and keep its
mode at 600 on both. Whoever has the file can act as the runner or as the portal, so it never goes in git,
chat or e-mail. To replace it, delete the file on both sides and run this again.
"""
import os
import sys
from pathlib import Path

ROOT = Path(os.environ.get("AICONSOLE_HOME") or Path(__file__).resolve().parent.parent).resolve()  # the owner's folder
sys.path.insert(0, str(ROOT / "_web"))
import link  # noqa: E402


def main(argv):
    path = Path(argv[0]) if argv else ROOT / "_local" / "runner.key"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        link.write_key(str(path))
    except FileExistsError:
        raise SystemExit(f"{path} already exists. Delete it first if you want a new key (and replace it on the other computer too).")
    print(f"Key written to {path} (mode 600). Copy it to the other computer yourself and keep it at mode 600.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
