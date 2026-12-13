#!/usr/bin/env python3
"""Check that a verification verdict is backed by evidence, not by the agent's word.

    python3 -I _tools/check-evidencia.py RUN_FOLDER

Reads RUN_FOLDER/06-verificacion.md (a line `veredicto: verificado | parcial | sin verificar`)
and RUN_FOLDER/evidencia/*.txt (first line `$ command`, second line `exit: N`, then the output).
Fails if the verdict is `verificado` and there is no command, or if the last check-like command
(test, lint, build, check, tsc, pytest, cargo, go test) exited with an error.
"""
import re
import sys
from pathlib import Path

CHECKLIKE = re.compile(r"\b(test|lint|build|check|tsc|pytest|cargo|go test)\b")


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    run = Path(sys.argv[1])
    verdict_file = run / "06-verificacion.md"
    if not verdict_file.exists():
        print("fail: 06-verificacion.md missing")
        return 1
    m = re.search(r"^veredicto:\s*(.+)$", verdict_file.read_text(), re.M | re.I)
    verdict = m.group(1).strip().lower() if m else ""
    files = sorted((run / "evidencia").glob("*.txt")) if (run / "evidencia").is_dir() else []
    commands = []
    for f in files:
        lines = f.read_text().splitlines()
        if len(lines) >= 2 and lines[0].startswith("$ ") and lines[1].startswith("exit:"):
            commands.append((lines[0][2:], int(lines[1].split(":", 1)[1].strip() or 1)))
    if verdict == "verificado":
        if not commands:
            print("fail: verdict is 'verificado' but no command was recorded")
            return 1
        last = [c for c in commands if CHECKLIKE.search(c[0])]
        if last and last[-1][1] != 0:
            print(f"fail: verdict is 'verificado' but `{last[-1][0]}` failed")
            return 1
    print(f"pass: verdict '{verdict or 'none'}', {len(commands)} command(s) recorded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
