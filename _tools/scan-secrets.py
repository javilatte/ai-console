#!/usr/bin/env python3
"""Look for secrets in the workspace before they are synced. Exit 1 if any is found.

    python3 -I _tools/scan-secrets.py [ROOT]

Pattern based: it finds the usual shapes (private keys, common token prefixes, assignments of
passwords), not everything. Add `secret-scan: ok` on a line to allow it. Third-party skills are
skipped: they are pinned by hash in skills.lock instead.
"""
import os
import stat
import re
import sys
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(os.environ.get("AICONSOLE_HOME") or Path(__file__).resolve().parent.parent).resolve()
SKIP_DIRS = {".git", "__pycache__", "node_modules", "skills", "ecc", "_archive", "vendor-icm", "evidencia", "_local", "_propuestas"}
PATTERNS = [
    ("private key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY")),
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{20,}")),
    ("npm token", re.compile(r"\bnpm_[A-Za-z0-9]{30,}")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("Anthropic or OpenAI key", re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{30,}")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}")),
    ("bearer token", re.compile(r"(?i)\bauthorization:\s*bearer\s+[A-Za-z0-9._~+/=-]{20,}")),
    ("password assignment", re.compile(r"(?i)\b(?:password|passwd|secret|token|api[_-]?key)\b\s*[:=]\s*[\"']?(?!\{|<|\$|pendiente|nombre|xxx)[A-Za-z0-9/+=_-]{12,}")),
]


def text_files(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            path = Path(dirpath) / name
            try:
                st = os.lstat(path)
                if not stat.S_ISREG(st.st_mode) or st.st_size > 2_000_000:  # no links, FIFOs or devices
                    continue
                data = path.read_bytes()
            except OSError:
                continue
            if b"\0" in data[:2048]:
                continue
            yield path, data.decode("utf-8", "replace")


def main():
    found = 0
    for path, text in text_files(ROOT):
        for n, line in enumerate(text.splitlines(), 1):
            if "secret-scan: ok" in line:
                continue
            for label, rx in PATTERNS:
                if rx.search(line):
                    print(f"{path.relative_to(ROOT)}:{n}: {label}")
                    found += 1
                    break
    print("secrets: none found" if not found else f"secrets: {found} possible match(es)")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
