"""Publish a project's folder to the server it is served from.

The owner writes, by hand and per computer, which projects may be published and where, in
`_local/despliegue.toml` (the web cannot edit that file):

    [jagoan-site]
    origen = "site"                              # folder inside the repository that is uploaded
    destino = "deploy@server.example:"           # user@host:path, the whole of it comes from this file
    clave = "~/.ssh/jagoan_deploy"               # a key that can only run rsync, never a login
    cache_bust = ["assets/site.css", "assets/site.js"]   # optional: bump ?v= in the HTML before uploading

It runs where the workspace is (the runner), never inside a console: the sandbox does not see the key.
Two steps, so the owner confirms what they saw: `preview` lists what would change and returns a digest,
`publish` only goes ahead with that same digest. It never deletes anything on the server."""
import hashlib
import os
import re
import subprocess
import tomllib
from pathlib import Path

import projects

DEST_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*@[A-Za-z0-9][A-Za-z0-9.:-]*:[A-Za-z0-9_./-]*$")
KEY_RE = re.compile(r"^[A-Za-z0-9_./~-]+$")  # no spaces or quotes: it goes inside rsync's `-e` string
SSH = ["ssh", "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
# never uploaded, whatever is in the folder: version control, secrets and the private installers
EXCLUDES = [".git/", ".gitignore", ".DS_Store", ".env", ".env.*", "*.pem", "*.key", "*.apk"]
BUST_RE = "{name}\\?v=[0-9A-Za-z]+"
MAX_HTML = 200
ITEM_RE = re.compile(r"^([<>ch.*][fdLDS][A-Za-z.+?]{7,9}) (.+)$")


class DeployError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def _config(root):
    f = Path(root) / "_local" / "despliegue.toml"
    if not f.exists():
        return {}
    try:
        return tomllib.loads(f.read_text())
    except (tomllib.TOMLDecodeError, OSError) as e:
        raise DeployError(422, f"_local/despliegue.toml no es válido: {e}")


def slugs(root):
    """Projects that can be published here (for the button): configured and with a repository on this computer."""
    try:
        cfg = _config(root)
    except DeployError:
        return []
    return sorted(s for s in cfg if isinstance(cfg[s], dict) and projects._route(root, s) is not None)


def _target(root, slug):
    try:
        projects._check_slug(root, slug)
    except projects.ProjectError as e:
        raise DeployError(e.status, e.message)
    section = _config(root).get(slug)
    if not isinstance(section, dict):
        raise DeployError(404, "este proyecto no está preparado para publicar (falta su sección en _local/despliegue.toml)")
    repo = projects._route(root, slug)
    if repo is None or not repo.is_dir():
        raise DeployError(409, "el proyecto no tiene carpeta en este equipo")
    origen, destino, clave = str(section.get("origen", "")), str(section.get("destino", "")), str(section.get("clave", ""))
    if not origen or origen.startswith("/") or ".." in Path(origen).parts:
        raise DeployError(422, "despliegue.toml: «origen» debe ser una carpeta dentro del repositorio")
    src = (repo / origen).resolve()
    if repo.resolve() not in src.parents or not src.is_dir():
        raise DeployError(422, "despliegue.toml: «origen» no existe dentro del repositorio")
    if not DEST_RE.match(destino):
        raise DeployError(422, "despliegue.toml: «destino» debe ser usuario@equipo:ruta")
    if not KEY_RE.match(clave):
        raise DeployError(422, "despliegue.toml: «clave» no es una ruta válida")
    key = Path(clave).expanduser()
    if not key.is_file():
        raise DeployError(409, "no encuentro la clave de despliegue en este equipo")
    bust = section.get("cache_bust", [])
    if not isinstance(bust, list) or not all(isinstance(b, str) and b and not b.startswith("/") and ".." not in Path(b).parts for b in bust):
        raise DeployError(422, "despliegue.toml: «cache_bust» es una lista de archivos dentro de «origen»")
    return {"src": src, "dest": destino, "key": key, "bust": bust}


def _env():
    return {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "USER") if k in os.environ}


def _rsync(t, dry):
    argv = ["rsync", "-rtO", "--chmod=F664,D775", "--no-links", "-i", "-e", " ".join(SSH + ["-i", str(t["key"])])]
    argv += [f"--exclude={x}" for x in EXCLUDES]
    if dry:
        argv.append("-n")
    argv += [f"{t['src']}/", t["dest"]]  # no --delete, ever
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=300, env=_env())
    except subprocess.TimeoutExpired:
        raise DeployError(504, "el servidor no responde (tiempo agotado)")
    except FileNotFoundError:
        raise DeployError(409, "rsync no está instalado en este equipo")
    if r.returncode != 0:
        raise DeployError(502, (r.stderr or r.stdout).strip().splitlines()[-1][:300] if (r.stderr or r.stdout).strip() else "rsync falló")
    return r.stdout


def _changes(out):
    rows = []
    for line in out.splitlines():
        m = ITEM_RE.match(line.strip())
        if not m or m.group(1)[1] == "d":  # folders on their own are not news
            continue
        rows.append({"path": m.group(2), "new": "+++++" in m.group(1)})
    return rows


def _bust_value(t):
    h = hashlib.sha1()
    for name in t["bust"]:
        f = (t["src"] / name)
        if not f.is_file():
            raise DeployError(422, f"cache_bust: no existe {name}")
        h.update(f.read_bytes())
    return h.hexdigest()[:8]


def _bust_plan(t):
    """The HTML files whose ?v= is out of date: [(path, new text)]."""
    if not t["bust"]:
        return []
    v, plan = _bust_value(t), []
    for n, page in enumerate(sorted(t["src"].rglob("*.html"))):
        if n >= MAX_HTML:
            break
        if page.is_symlink() or not page.is_file():
            continue
        text = page.read_text(errors="replace")
        new = text
        for name in t["bust"]:
            new = re.sub(BUST_RE.format(name=re.escape(name)), f"{name}?v={v}", new)
        if new != text:
            plan.append((page, new))
    return plan


def _digest(rows, plan, src):
    h = hashlib.sha256()
    for r in rows:
        h.update(f"{r['path']}\0{r['new']}\n".encode())
    for page, new in plan:
        h.update(f"bust:{page.relative_to(src)}\0{hashlib.sha256(new.encode()).hexdigest()}\n".encode())
    return h.hexdigest()


def preview(root, slug):
    t = _target(root, slug)
    rows, plan = _changes(_rsync(t, True)), _bust_plan(t)
    return {"slug": slug, "destino": t["dest"], "changes": rows[:300], "total": len(rows), "bust": [str(p.relative_to(t["src"])) for p, _ in plan], "digest": _digest(rows, plan, t["src"])}


def publish(root, slug, digest):
    t = _target(root, slug)
    rows, plan = _changes(_rsync(t, True)), _bust_plan(t)
    if not isinstance(digest, str) or digest != _digest(rows, plan, t["src"]):
        raise DeployError(409, "lo que se iba a subir ha cambiado desde que lo revisaste; vuelve a mirarlo")
    for page, new in plan:
        tmp = page.with_name(f".{page.name}.deploy.tmp")
        tmp.write_text(new)
        os.replace(tmp, page)
    done = _changes(_rsync(t, False))
    return {"uploaded": len(done), "paths": [r["path"] for r in done[:300]]}
