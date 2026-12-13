#!/usr/bin/env python3
"""Walk test for Optimia, automated as far as a script can. Exit 1 if anything fails.

    python3 -I _tools/check.py [--no-git]

Checks: links and Inputs paths resolve; AGENTS.md is a short router and the pointers are one-liners;
skills have a SKILL.md whose name is the folder name; skills match skills.lock; agents have the
required fields and point at principles and skills that exist; every flow stage has a contract;
every project has a card; no secrets; no AI attribution in the git history; and the words the owner
banned are absent.
"""
import re
import subprocess
import os
import sys
from pathlib import Path

PRODUCT = Path(__file__).resolve().parent.parent
ROOT = Path(os.environ.get("AICONSOLE_HOME") or PRODUCT).resolve()  # the owner's folder (the product itself unless it is kept apart)
FAILS = []


def fail(msg):
    FAILS.append(msg)
    print("FAIL", msg)


def ok(msg):
    print("ok  ", msg)


def meta(path):
    m = re.match(r"---\n(.*?)\n---\n", path.read_text(), re.S)
    out = {}
    if m:
        for line in m.group(1).splitlines():
            if ":" in line and not line.startswith(" "):
                k, v = line.split(":", 1)
                out[k.strip()] = v.strip()
    return out


def run(*cmd):
    return subprocess.run([sys.executable, "-I", *cmd], cwd=ROOT, capture_output=True, text=True)


def check_links():
    r = run("_tools/vendor-icm/links.py", str(ROOT), "--skip", "skills", "--skip", "principios", "--skip", "agentes/_externos", "--skip", "agentes/ecc", "--skip", "comandos")
    (ok if r.returncode == 0 else fail)("links and Inputs paths resolve" + ("" if r.returncode == 0 else "\n" + r.stdout + r.stderr))


def check_entry():
    lines = (ROOT / "AGENTS.md").read_text().splitlines()
    (ok if len(lines) <= 60 else fail)(f"AGENTS.md has {len(lines)} lines (max 60)")
    for name in ("CLAUDE.md", "GEMINI.md"):
        text = (ROOT / name).read_text().strip()
        (ok if re.fullmatch(r"@\S*AGENTS\.md", text) else fail)(f"{name} is a one-line pointer")


def check_skills():
    names = []
    found = []
    for d in sorted((ROOT / "skills").iterdir()):
        if not d.is_dir():
            continue
        if d.name == "ecc":
            found += [(f"ecc/{e.name}", e) for e in sorted(d.iterdir()) if e.is_dir()]
            active = (d / "ACTIVAS").read_text().split() if (d / "ACTIVAS").exists() else []
            for a in active:
                if not (d / a / "SKILL.md").exists():
                    fail(f"skills/ecc/ACTIVAS lists {a}, which does not exist")
        else:
            found.append((d.name, d))
    for rel, d in found:
        f = d / "SKILL.md"
        if not f.exists():
            fail(f"skills/{rel} has no SKILL.md")
            continue
        m = meta(f)
        names.append(rel)
        if m.get("name") != d.name or not m.get("description"):
            fail(f"skills/{rel}: name must equal the folder and description must exist")
    ok(f"{len(names)} skills have a valid SKILL.md") if not any("skills/" in x for x in FAILS) else None
    r = run("_tools/lock-skills.py", "--check")
    (ok if r.returncode == 0 else fail)("skills match skills.lock" + ("" if r.returncode == 0 else "\n" + r.stdout))
    return set(names)


def check_agents(skills):
    principles = {d.name for d in (ROOT / "memoria" / "principios").iterdir() if d.is_dir()}
    count = 0
    for f in sorted((ROOT / "agentes").glob("*.md")):
        if f.name == "CONTEXT.md":
            continue
        m = meta(f)
        count += 1
        for key in ("nombre", "titulo", "acceso", "razonamiento", "principios", "skills"):
            if key not in m:
                fail(f"agentes/{f.name}: missing {key}")
        if m.get("nombre") != f.stem:
            fail(f"agentes/{f.name}: nombre must equal the file name")
        if m.get("acceso") not in ("leer", "editar"):
            fail(f"agentes/{f.name}: acceso must be leer or editar")
        if m.get("razonamiento") not in ("alto", "medio", "bajo"):
            fail(f"agentes/{f.name}: razonamiento must be alto, medio or bajo")
        for p in [x.strip() for x in m.get("principios", "").strip("[]").split(",") if x.strip()]:
            if p not in principles:
                fail(f"agentes/{f.name}: unknown principle {p}")
        for s in [x.strip() for x in m.get("skills", "").strip("[]").split(",") if x.strip()]:
            if s not in skills:
                fail(f"agentes/{f.name}: unknown skill {s}")
    ok(f"{count} agents checked")


def check_flows():
    count = 0
    for f in sorted((ROOT / "flujos").glob("*/[0-9][0-9]_*/CONTEXT.md")):
        count += 1
        text = f.read_text()
        for section in ("## Inputs", "## Process", "## Outputs", "## Check"):
            if section not in text:
                fail(f"{f.relative_to(ROOT)}: missing {section}")
        if len(text) > 8000 * 3:
            fail(f"{f.relative_to(ROOT)}: contract too long")
    ok(f"{count} stage contracts have all four sections")


def check_projects():
    count = 0
    for d in sorted((ROOT / "proyectos").iterdir()):
        if not d.is_dir() or d.name in ("empresa",):
            continue
        card = d / "PROYECTO.md"
        if not card.exists():
            fail(f"proyectos/{d.name}: no PROYECTO.md")
            continue
        count += 1
        m = meta(card)
        for key in ("slug", "nombre", "tipo", "clasificacion", "estado", "producto", "aprendizaje"):
            if key not in m:
                fail(f"proyectos/{d.name}/PROYECTO.md: missing {key}")
        if d.name != "_plantilla" and m.get("slug") != d.name:
            fail(f"proyectos/{d.name}/PROYECTO.md: slug must equal the folder")
    ok(f"{count} project cards checked")


def check_banned():
    bad = []
    word = re.compile(r"\btinto\b", re.I)
    for f in ROOT.rglob("*"):
        if not f.is_file() or ".git" in f.parts or "skills" in f.relative_to(ROOT).parts[:1] or "ecc" in f.relative_to(ROOT).parts[:2] or f.suffix not in (".md", ".py", ".sh", ".toml", ".service", ".timer", ""):
            continue
        if f.name == "check.py":
            continue
        try:
            if word.search(f.read_text()):
                bad.append(str(f.relative_to(ROOT)))
        except (UnicodeDecodeError, OSError):
            pass
    (ok if not bad else fail)("no banned reference" + ("" if not bad else ": " + ", ".join(bad)))


def check_git():
    if "--no-git" in sys.argv or not (ROOT / ".git").exists():
        return
    log = subprocess.run(["git", "log", "--format=%B"], cwd=ROOT, capture_output=True, text=True).stdout
    hit = re.search(r"(?im)^(co-authored-by|claude-session):|generated with", log)
    (ok if not hit else fail)("no AI attribution in the git history" + ("" if not hit else f": {hit.group(0)}"))


def check_web():
    for folder, label in (("_web", "editor"), ("_tools", "tools")):
        r = subprocess.run([sys.executable, "-I", "-m", "unittest", "discover", "-s", folder, "-p", "test_*.py"], cwd=ROOT, capture_output=True, text=True)
        (ok if r.returncode == 0 else fail)(f"{label} tests pass" + ("" if r.returncode == 0 else "\n" + r.stderr[-1500:]))


def main():
    if ROOT != PRODUCT:  # the owner's folder: its own files only; the product is checked in its own repo
        check_entry()
        check_projects()
        check_banned()
        r = run(str(PRODUCT / "_tools" / "scan-secrets.py"), str(ROOT))
        (ok if r.returncode == 0 else fail)("no secrets" + ("" if r.returncode == 0 else "\n" + r.stdout))
        check_git()
        print(f"\n{len(FAILS)} failure(s)" if FAILS else "\nall checks passed")
        return 1 if FAILS else 0
    check_links()
    check_entry()
    skills = check_skills()
    check_agents(skills)
    check_flows()
    check_projects()
    check_banned()
    r = run(str(PRODUCT / "_tools" / "scan-secrets.py"), str(ROOT))
    (ok if r.returncode == 0 else fail)("no secrets" + ("" if r.returncode == 0 else "\n" + r.stdout))
    check_web()
    check_git()
    print(f"\n{len(FAILS)} failure(s)" if FAILS else "\nall checks passed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
