#!/usr/bin/env python3
"""The owner's concept map and review queue.

    python3 -I _tools/aprendizaje.py add <slug> "<claim>" [--estado comprendido] [--origen PATH] [--premisas a,b]
    python3 -I _tools/aprendizaje.py graph          the concept tree as JSON (nodes, edges, due, debt)
    python3 -I _tools/aprendizaje.py debt           write aprendizaje/deuda.md and print the count
    python3 -I _tools/aprendizaje.py list           write aprendizaje/mapa/_index.md
    python3 -I _tools/aprendizaje.py due [--today D]  write aprendizaje/repaso/cola.md and print it
    python3 -I _tools/aprendizaje.py grade <slug> ok|fail [--today D]

A concept is one note. Passing a review lengthens its interval (1, 3, 7, 21, 60 days); failing
resets it. It stores ideas, not scores of the person.
"""
import datetime as dt
import re
import os
import sys
from pathlib import Path

ROOT = Path(os.environ.get("AICONSOLE_HOME") or Path(__file__).resolve().parent.parent).resolve()  # the owner's folder
MAP = ROOT / "aprendizaje" / "mapa"
LADDER = [1, 3, 7, 21, 60]


def today(args):
    return dt.date.fromisoformat(args[args.index("--today") + 1]) if "--today" in args else dt.date.today()


def read(path):
    text = path.read_text()
    m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
    if not m:  # a note without frontmatter must not break the whole map
        return {}, text
    meta = dict(line.split(":", 1) for line in m.group(1).splitlines() if ":" in line)
    return {k.strip(): v.strip() for k, v in meta.items()}, m.group(2)


def write(path, meta, body):
    path.write_text("---\n" + "".join(f"{k}: {v}\n" for k, v in meta.items()) + "---\n" + body)


def notes():
    return sorted(p for p in MAP.glob("*.md") if p.name not in ("CONTEXT.md", "_index.md"))


PENDING = ("nuevo", "visto")
SLUG = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


def title_of(body, fallback):
    m = re.search(r"^# (.+)$", body, re.M)
    return m.group(1) if m else fallback


def load(t):
    """Every concept as a node, plus the edges between them. Unknown premises are ignored."""
    raw = {}
    for p in notes():
        meta, body = read(p)
        raw[p.stem] = (meta, body)
    nodes, edges = [], []
    for slug, (meta, body) in raw.items():
        try:
            due = meta.get("estado") in ("comprendido", "dominado") and dt.date.fromisoformat(meta.get("revisar", "")) <= t
        except ValueError:
            due = False
        premises = [x.strip() for x in meta.get("premisas", "").split(",") if SLUG.fullmatch(x.strip()) and x.strip() in raw and x.strip() != slug]
        nodes.append({"id": slug, "title": title_of(body, slug), "estado": meta.get("estado", "nuevo"), "visto": meta.get("visto", ""),
                      "revisar": meta.get("revisar", ""), "origen": meta.get("origen", ""), "debt": meta.get("estado") in PENDING, "due": due, "premisas": premises})
        edges += [{"from": x, "to": slug} for x in premises]
    depth = {}

    def level(slug, seen=()):
        if slug in depth:
            return depth[slug]
        if slug in seen:  # a cycle in the notes: do not loop
            return 0
        prem = next(n for n in nodes if n["id"] == slug)["premisas"]
        depth[slug] = 1 + max((level(x, seen + (slug,)) for x in prem), default=-1)
        return depth[slug]

    for n in nodes:
        n["nivel"] = level(n["id"])
    return nodes, edges


def cmd_graph(args):
    import json

    nodes, edges = load(today(args))
    debt = sorted((n for n in nodes if n["debt"]), key=lambda n: (n["visto"], n["id"]))
    print(json.dumps({"nodes": nodes, "edges": edges, "due": [n["id"] for n in nodes if n["due"]], "debt": [n["id"] for n in debt]}, ensure_ascii=False))
    return 0


def cmd_debt(args):
    nodes, _ = load(today(args))
    debt = sorted((n for n in nodes if n["debt"]), key=lambda n: (n["visto"], n["id"]))
    rows = "\n".join(f"| {n['visto']} | [{n['id']}](mapa/{n['id']}.md) | {n['title']} | {n['origen']} |" for n in debt)
    (ROOT / "aprendizaje" / "deuda.md").write_text(
        "# Deuda de conocimiento (generada: no se edita)\n\nConceptos que el cambio introdujo y que aún no has entendido. No bloquean ninguna tarea: se saldan con un repaso o con «enséñame esto».\n\n"
        + ("| Desde | Concepto | Afirmación | De dónde viene |\n|---|---|---|---|\n" + rows + "\n" if debt else "Sin deuda.\n"))
    print(f"{len(debt)} pending concept(s)")
    return 0


def cmd_add(args):
    slug, claim = args[0], args[1]
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", slug):
        print("slug must be kebab-case")
        return 2
    path = MAP / f"{slug}.md"
    if path.exists():
        print(f"{slug} already exists")
        return 1
    estado = args[args.index("--estado") + 1] if "--estado" in args else "comprendido"
    origen = args[args.index("--origen") + 1] if "--origen" in args else "sesion"
    t = today(args)
    if estado not in ("nuevo", "visto", "comprendido", "dominado"):
        print("estado must be nuevo, visto, comprendido or dominado")
        return 2
    meta = {"tipo": "concepto", "estado": estado, "visto": t.isoformat(), "revisar": (t + dt.timedelta(days=1)).isoformat(), "intervalo": 1, "origen": origen}
    if "--premisas" in args:
        premises = [x for x in args[args.index("--premisas") + 1].split(",") if x]
        bad = [x for x in premises if not SLUG.fullmatch(x) or not (MAP / f"{x}.md").exists()]
        if bad:
            print(f"unknown premise(s): {', '.join(bad)}")
            return 2
        meta["premisas"] = ", ".join(premises)
    write(path, meta, f"# {claim}\n\n## Afirmación\n{claim}\n\n## Porque\n\n## En mis proyectos\n")
    print(f"added {slug}")
    return 0


def cmd_list():
    rows = []
    for p in notes():
        meta, body = read(p)
        title = re.search(r"^# (.+)$", body, re.M)
        rows.append(f"| [{p.stem}]({p.name}) | {meta.get('estado', '')} | {meta.get('revisar', '')} | {title.group(1) if title else ''} |")
    (MAP / "_index.md").write_text("# Índice del mapa (generado: no se edita)\n\n| Concepto | Estado | Revisar | Afirmación |\n|---|---|---|---|\n" + "\n".join(rows) + "\n")
    print(f"{len(rows)} concept(s) indexed")
    return 0


def cmd_due(args):
    t = today(args)
    due = []
    for p in notes():
        meta, body = read(p)
        if meta.get("estado") in ("comprendido", "dominado") and dt.date.fromisoformat(meta["revisar"]) <= t:
            due.append((meta["revisar"], p.stem))
    due.sort()
    (ROOT / "aprendizaje" / "repaso" / "cola.md").write_text(
        f"# Cola de repaso (generada el {t}: no se edita)\n\n" + ("\n".join(f"- `{s}` (desde {d})" for d, s in due) or "Nada que repasar hoy.") + "\n")
    print("\n".join(s for _, s in due) if due else "nothing due")
    return 0


def cmd_grade(args):
    path = MAP / f"{args[0]}.md"
    if not path.exists() or args[1] not in ("ok", "fail"):
        print("usage: grade <slug> ok|fail")
        return 2
    meta, body = read(path)
    t = today(args)
    if args[1] == "ok":
        current = int(meta.get("intervalo", 1))
        nxt = next((i for i in LADDER if i > current), LADDER[-1])
        meta.update(intervalo=nxt, revisar=(t + dt.timedelta(days=nxt)).isoformat(), estado="dominado" if nxt >= LADDER[-1] else "comprendido")
    else:
        meta.update(intervalo=1, revisar=(t + dt.timedelta(days=1)).isoformat(), estado="visto")
    meta["visto"] = t.isoformat()
    write(path, meta, body)
    print(f"{args[0]}: next review {meta['revisar']}")
    return 0


def main():
    return main_with(sys.argv[1:])


def main_with(a):
    if not a:
        print(__doc__)
        return 2
    cmd, rest = a[0], a[1:]
    return {"add": lambda: cmd_add(rest), "list": cmd_list, "due": lambda: cmd_due(rest), "graph": lambda: cmd_graph(rest), "debt": lambda: cmd_debt(rest), "grade": lambda: cmd_grade(rest)}.get(cmd, lambda: print(__doc__) or 2)()


if __name__ == "__main__":
    sys.exit(main())
