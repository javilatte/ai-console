#!/usr/bin/env python3
"""Look for what must not leave a folder that is about to become public.

    python3 -I _tools/scan-public.py [folder] [--deny FILE] [--ignore GLOB]

Generic checks (email addresses, private and Tailscale IP addresses, home folders) run everywhere. The owner's own
words (name, domain, machine and project names) are NOT in this file, because this repo is public: they come from
a deny list, one regular expression per line, by default `_local/publico-deny.txt` of the owner's folder
(AICONSOLE_HOME), which is never synced. Exit code 1 if anything is found.
"""
import argparse
import fnmatch
import os
import re
import sys
from pathlib import Path

SKIP_DIRS = {".git", "__pycache__", "node_modules"}
SKIP_SUFFIX = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".woff", ".woff2", ".pdf", ".zip", ".gz"}
EXAMPLE_DOMAINS = r"(?:example\.(?:com|org|net)|users\.noreply\.github\.com|noreply\.github\.com|test\.com|localhost)"

GENERIC = {
    "email": re.compile(r"\b[A-Za-z0-9._%+-]+@(?!" + EXAMPLE_DOMAINS + r"\b)[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b"),
    "lan-ip": re.compile(r"\b(?:192\.168|10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b"),
    "tailscale-ip": re.compile(r"\b100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}\b"),
    "home-folder": re.compile(r"/home/[a-z_][a-z0-9_-]*/|/Users/[A-Za-z0-9_-]+/"),
}
# Values that are examples by their nature: the git@ of a clone address, the first hosts of the usual example
# networks, and placeholder user names. The owner's real addresses are caught by the deny list instead.
ALLOWED = re.compile(
    r"^(?:git@github\.com|git@gitlab\.com|git@bitbucket\.org"
    r"|100\.64\.0\.\d{1,3}|192\.168\.(?:0|1)\.\d{1,3}|10\.0\.0\.\d{1,3}"
    r"|/home/(?:user|you|youruser|gituser|example|ana)/)$"
)


def load_deny(path):
    rules = {}
    try:
        lines = Path(path).read_text().splitlines()
    except OSError:
        return rules
    for n, line in enumerate(lines, 1):
        line = line.strip()
        if line and not line.startswith("#"):
            rules[f"deny:{line}"] = re.compile(line, re.I)
    return rules


def text_files(root):
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            p = Path(dirpath, name)
            if p.suffix.lower() in SKIP_SUFFIX or p.is_symlink():
                continue
            yield p


def scan(root, deny, ignore=()):
    root = Path(root).resolve()
    rules = {**GENERIC, **deny}
    found = []
    for p in text_files(root):
        rel = p.relative_to(root).as_posix()
        if any(fnmatch.fnmatch(rel, g) for g in ignore):
            continue
        try:
            text = p.read_text(errors="strict")
        except (UnicodeDecodeError, OSError):
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for name, rx in rules.items():
                for m in rx.finditer(line):
                    if ALLOWED.match(m.group(0)):
                        continue
                    found.append((p.relative_to(root).as_posix(), lineno, name, m.group(0)))
    return found


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("folder", nargs="?", default=".")
    home = Path(os.environ.get("AICONSOLE_HOME") or Path(__file__).resolve().parent.parent)
    ap.add_argument("--ignore", action="append", default=[], metavar="GLOB", help="skip matching paths, e.g. 'skills/ecc/*' (third-party text)")
    ap.add_argument("--deny", default=str(home / "_local" / "publico-deny.txt"))
    args = ap.parse_args(argv)
    found = scan(args.folder, load_deny(args.deny), args.ignore)
    for f, n, rule, hit in found:
        print(f"{f}:{n}: {rule}: {hit}")
    print(f"public scan: {len(found)} finding(s)" if found else "public scan: nothing found")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
