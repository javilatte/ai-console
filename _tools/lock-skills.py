#!/usr/bin/env python3
"""Pin every skill by hash so a change in a third-party skill never goes unnoticed.

    python3 -I _tools/lock-skills.py --update   write skills.lock
    python3 -I _tools/lock-skills.py --check    compare the skills with skills.lock (exit 1 on any difference)

The hash covers every file of a skill folder (path and content). Review a change with `diff`
before running --update.
"""
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "skills"
LOCK = ROOT / "skills.lock"


def digest(folder):
    h = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        h.update(str(path.relative_to(folder)).encode())
        h.update(b"\0")
        h.update(path.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def folders():
    """Every skill folder: skills/<name> and the bundled collection skills/ecc/<name>."""
    for d in sorted(SKILLS.iterdir()):
        if not d.is_dir():
            continue
        if (d / "SKILL.md").exists():
            yield d.name, d
        elif d.name == "ecc":
            for e in sorted(d.iterdir()):
                if e.is_dir() and (e / "SKILL.md").exists():
                    yield f"ecc/{e.name}", e


def current():
    pins = {name: digest(d) for name, d in folders()}
    for extra in ("agentes/ecc", "comandos/ecc", "_web/static/vendor"):  # bundled third-party agents and commands, pinned as one block
        if (ROOT / extra).is_dir():
            pins[extra] = digest(ROOT / extra)
    return pins


def read_lock():
    if not LOCK.exists():
        return {}
    pairs = (line.split() for line in LOCK.read_text().splitlines() if line.strip() and not line.startswith("#"))
    return {name: sha for sha, name in (p for p in pairs if len(p) == 2)}


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "--check"
    now = current()
    if mode == "--update":
        LOCK.write_text("# sha256  skill   (python3 -I _tools/lock-skills.py --update)\n" + "".join(f"{sha}  {name}\n" for name, sha in now.items()))
        print(f"skills.lock: {len(now)} skills pinned")
        return 0
    locked = read_lock()
    problems = [f"changed: {n}" for n in now if n in locked and locked[n] != now[n]]
    problems += [f"not pinned: {n}" for n in now if n not in locked]
    problems += [f"missing: {n}" for n in locked if n not in now]
    for p in problems:
        print(p)
    print("skills.lock: ok" if not problems else f"skills.lock: {len(problems)} difference(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
