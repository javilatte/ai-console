"""Creating a project from the web: the project's card in Optimia and, if the owner wants, its folder.

Runs on the runner, where the workspace is. Everything the browser sends is checked here: the folder
can only be a direct child of one of the owner's *bases* (from `_local/rutas.toml` `[bases]`, by default
~/Documents and ~/Documents/GitHub), and a clone only accepts https or ssh addresses.
"""
import os
import re
import shutil
import time
import tomllib
from pathlib import Path

import layers

SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
FOLDER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
URL_RE = re.compile(r"^(https://[A-Za-z0-9][A-Za-z0-9._~:/@%+-]{0,300}|git@[A-Za-z0-9][A-Za-z0-9.-]{0,100}:[A-Za-z0-9][A-Za-z0-9._/-]{0,200})$")
MODES = ("nuevo", "existente", "clonar")
KINDS = ("personal", "empresa")
LEVELS = ("estricto", "normal", "ligero", "off")
DEFAULT_BASES = {"Documents": "~/Documents", "GitHub": "~/Documents/GitHub"}


class ProjectError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def rutas_file(root):
    return Path(root) / "_local" / "rutas.toml"


def read_rutas(root):
    f = rutas_file(root)
    try:
        return tomllib.loads(f.read_text()) if f.exists() else {}
    except tomllib.TOMLDecodeError as e:
        raise ProjectError(422, f"_local/rutas.toml no es válido: {e}")


def bases(root, home=None):
    """{id: Path}: where the owner lets projects live. Never `/` or the whole home."""
    home = Path(home or Path.home()).resolve()
    configured = read_rutas(root).get("bases")
    raw = configured if isinstance(configured, dict) and configured else DEFAULT_BASES
    out = {}
    for name, value in raw.items():
        path = Path(str(value)).expanduser()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,30}", str(name)) or not path.is_absolute():
            continue
        resolved = path.resolve()
        if resolved in (Path("/"), home):
            continue
        out[str(name)] = resolved
    return out


def remote_allowed(root, url):
    """May the web point `origin` at this address? Only under a prefix the owner wrote by hand in _local/rutas.toml:
        [remoto]
        permitidos = ["https://github.com/<you>/", "git@github.com:<you>/"]
    The editor can't write that file. Without this, a stolen session could aim origin at its own server and let the
    next sync pull code into _tools/, which the runner executes."""
    try:
        section = read_rutas(root).get("remoto", {})
    except ProjectError:
        return False
    listed = section.get("permitidos", []) if isinstance(section, dict) else []
    if not isinstance(listed, list):
        return False
    prefixes = [x for x in listed if isinstance(x, str) and len(x) > len("https://x/") and x.endswith(("/", ":"))]
    return _plain_url(url) and any(url.startswith(x) for x in prefixes)


def _plain_url(url):
    """The address as typed is the address that is used: no %-encoding, backslashes, query, or `.`/`..` path
    segments (`https://github.com/me/../evil/x` starts with the owner's prefix but git's HTTP layer would go to /evil/x)."""
    if not isinstance(url, str) or any(c in url for c in "%\\?# \t\r\n\0"):
        return False
    if url.startswith("https://"):
        segments = url[len("https://"):].split("/")[1:]
    elif url.startswith("git@") and ":" in url:
        segments = url.split(":", 1)[1].split("/")
    else:
        return False
    return all(s not in (".", "..") for s in segments)


def options(root, home=None):
    """What the form offers: the bases, with the folders in each that are not projects yet."""
    registered = {Path(str(v)).expanduser().resolve() for v in read_rutas(root).get("rutas", {}).values() if str(v) != "pendiente"}
    out = []
    for name, path in bases(root, home).items():
        folders = []
        if path.is_dir():
            for child in sorted(path.iterdir(), key=lambda p: p.name.lower()):
                if child.is_dir() and not child.is_symlink() and not child.name.startswith(".") and child.resolve() not in registered and FOLDER_RE.match(child.name):
                    folders.append(child.name)
        out.append({"id": name, "path": str(path), "exists": path.is_dir(), "folders": folders})
    return {"bases": out, "modes": list(MODES)}


def _target(base_path, folder):
    """The folder inside a base, as long as it really is a direct child of it."""
    if not isinstance(folder, str) or not FOLDER_RE.match(folder) or folder in (".", ".."):
        raise ProjectError(400, "nombre de carpeta no válido (letras, números, . _ -)")
    target = base_path / folder
    if target.is_symlink():
        raise ProjectError(400, "esa carpeta es un enlace simbólico")
    if target.resolve().parent != base_path.resolve():
        raise ProjectError(400, "la carpeta tiene que estar directamente dentro de la base")
    return target


def _fill_card(card, slug, name, kind, what, level, remote):
    text = card.read_text()
    text = text.replace("{slug}", slug).replace("{Nombre}", name)
    text = text.replace("tipo: personal | empresa", f"tipo: {kind}")
    text = text.replace("clasificacion: privado | confidencial", "clasificacion: " + ("confidencial" if kind == "empresa" else "privado"))
    text = text.replace("estado: idea | en-curso | mantenimiento | pausado | archivado", "estado: en-curso")
    text = text.replace("remoto: {URL del repositorio o «ninguno»}", f"remoto: {remote or 'ninguno'}")
    text = text.replace("producto: si | no", "producto: no")
    text = text.replace("aprendizaje: normal", f"aprendizaje: {level}")
    text = text.replace("{Una frase: qué es y para quién.}", what or "Pendiente de describir.")
    card.write_text(text)


def _register(root, slug, path):
    """Put `slug = "path"` under [rutas] without disturbing the rest of the file."""
    f = rutas_file(root)
    f.parent.mkdir(exist_ok=True, mode=0o700)
    lines = f.read_text().splitlines() if f.exists() else []
    line = f'{slug} = "{path}"'
    for i, existing in enumerate(lines):
        if existing.strip() == "[rutas]":
            lines.insert(i + 1, line)
            break
    else:
        lines += ["[rutas]", line]
    f.write_text("\n".join(lines) + "\n")
    if "rutas" not in tomllib.loads(f.read_text()):
        raise ProjectError(500, "no se pudo registrar la ruta")


def create(root, body, run, home=None):
    """Create a project. `run(args, env=None, timeout=...)` -> (code, output) runs git."""
    root = Path(root)
    slug, mode = body.get("slug"), body.get("modo", "nuevo")
    if not isinstance(slug, str) or not SLUG_RE.match(slug):
        raise ProjectError(400, "el identificador va en minúsculas y con guiones, p. ej. mi-proyecto")
    if mode not in MODES:
        raise ProjectError(400, "modo no válido")
    kind, level = body.get("tipo", "personal"), body.get("aprendizaje", "normal")
    if kind not in KINDS or level not in LEVELS:
        raise ProjectError(400, "tipo o nivel de aprendizaje no válido")
    name = str(body.get("nombre") or slug).strip()[:80] or slug
    if "\n" in name or "{" in name:
        raise ProjectError(400, "nombre no válido")
    what = str(body.get("descripcion") or "").strip()[:240].replace("\n", " ")
    if (root / "proyectos" / slug).exists():
        raise ProjectError(409, f"ya existe un proyecto «{slug}»")
    if slug in read_rutas(root).get("rutas", {}):
        raise ProjectError(409, f"«{slug}» ya está en _local/rutas.toml")

    allowed = bases(root, home)
    base_id = body.get("base")
    if base_id not in allowed:
        raise ProjectError(400, "esa ubicación no está permitida (se configura en _local/rutas.toml, sección [bases])")
    base_path = allowed[base_id]
    target = _target(base_path, body.get("carpeta") or slug)

    remote, url = "", str(body.get("url") or "").strip()
    created = False
    if mode == "existente":
        if not target.is_dir():
            raise ProjectError(404, "esa carpeta no existe")
    else:
        if target.exists() and (not target.is_dir() or any(target.iterdir())):
            raise ProjectError(409, "esa carpeta ya existe y no está vacía")
        base_path.mkdir(parents=True, exist_ok=True)
        if mode == "clonar":
            if not URL_RE.match(url) or (url.startswith("https://") and "@" in url.split("/")[2]):
                raise ProjectError(400, "la dirección tiene que ser https://… o git@host:ruta, sin usuario ni contraseña dentro")
            code, out = run(["git", "-c", "protocol.file.allow=never", "clone", "--no-recurse-submodules", "--", url, str(target)],
                            env={"GIT_ALLOW_PROTOCOL": "https:ssh", "GIT_TERMINAL_PROMPT": "0"}, timeout=300)
            if code != 0:
                raise ProjectError(422, "no se pudo clonar: " + out[-300:])
            remote, created = url, True
        else:
            target.mkdir(exist_ok=True)
            created = True
            code, out = run(["git", "init", "-q", "-b", "main", str(target)])
            if code != 0:
                shutil.rmtree(target, ignore_errors=True)
                raise ProjectError(500, "git init falló: " + out[-200:])
            (target / "README.md").write_text(f"# {name}\n\n{what}\n" if what else f"# {name}\n")

    card_dir = root / "proyectos" / slug
    try:
        template = root / "proyectos" / "_plantilla"  # the owner's own template wins over the product's
        shutil.copytree(template if template.is_dir() else layers.PRODUCT / "proyectos" / "_plantilla", card_dir)
        _fill_card(card_dir / "PROYECTO.md", slug, name, kind, what, level, remote)
        _register(root, slug, target)
    except (OSError, ProjectError):
        shutil.rmtree(card_dir, ignore_errors=True)
        if created:
            shutil.rmtree(target, ignore_errors=True)
        raise
    return {"slug": slug, "path": f"proyectos/{slug}/PROYECTO.md", "folder": str(target)}


# ----- deleting -----
# "Delete" never destroys: the card (and, if asked, the repo folder) is moved into _local/papelera/,
# which the owner can empty by hand. The repo folder is only touched when it sits directly inside one
# of the allowed bases, and the dialog warns first about work that is not saved anywhere else.

# A console can rewrite a project's .git (rename it and build a new one), so any git run on the host inside a
# project folder starts with the settings that would execute something from that repo's own config switched off.
SAFE_GIT = ["-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "core.pager=cat", "-c", "protocol.ext.allow=never", "-c", "diff.external="]


def _repo_trustworthy(path, run):
    """May host git run in this folder? Only if .git is a real directory whose own config defines no filter, include
    or diff driver: those run commands, and a console can write that config (SAFE_GIT can't switch them off)."""
    git = Path(path) / ".git"
    if git.is_symlink() or not git.is_dir():
        return False
    code, out = run(["git", *SAFE_GIT, "-C", str(path), "config", "--local", "--get-regexp", r"^(filter|include|includeif|diff|merge)\."])
    return code == 1 and not out.strip()  # exit 1 = nothing matched


def _repo_state(path, run):
    """(uncommitted files, commits that exist in no remote). Unknown counts as 0 when git cannot tell."""
    code, out = run(["git", *SAFE_GIT, "-C", str(path), "status", "--porcelain"])
    dirty = len([line for line in out.splitlines() if line.strip()]) if code == 0 else 0
    code, out = run(["git", *SAFE_GIT, "-C", str(path), "rev-list", "--count", "HEAD", "--not", "--remotes"])
    unpushed = int(out.strip()) if code == 0 and out.strip().isdigit() else 0
    return dirty, unpushed


def _route(root, slug):
    value = read_rutas(root).get("rutas", {}).get(slug)
    if not value or str(value) == "pendiente":
        return None
    return Path(str(value)).expanduser()


def _check_slug(root, slug):
    if not isinstance(slug, str) or not SLUG_RE.match(slug) or slug == "empresa":
        raise ProjectError(400, "proyecto no válido")
    if not (root / "proyectos" / slug).is_dir():
        raise ProjectError(404, "ese proyecto no existe")


def delete_info(root, slug, run, home=None):
    """What deleting `slug` would touch, for the confirmation dialog."""
    root = Path(root)
    _check_slug(root, slug)
    repo = _route(root, slug)
    info = {"slug": slug, "repo": "", "canMoveRepo": False, "dirty": 0, "unpushed": 0, "unsure": False}
    if repo is not None and repo.is_dir():
        info["repo"] = str(repo)
        resolved = repo.resolve()
        inside = any(resolved.parent == b and not repo.is_symlink() for b in bases(root, home).values())
        info["canMoveRepo"] = inside
        if inside and _repo_trustworthy(resolved, run):
            info["dirty"], info["unpushed"] = _repo_state(resolved, run)
        elif inside:
            info["unsure"] = True  # not looked at: its git setup could run something
    return info


def _unregister(root, slug):
    f = rutas_file(root)
    if not f.exists():
        return
    lines, out, in_rutas = f.read_text().splitlines(), [], False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("["):
            in_rutas = stripped == "[rutas]"
        if in_rutas and re.match(rf"^{re.escape(slug)}\s*=", stripped):
            continue
        out.append(line)
    f.write_text("\n".join(out) + "\n")
    tomllib.loads(f.read_text())  # never leave a broken file behind


def _to_system_trash(path, run):
    """Put a folder in the desktop's own trash (recoverable from the file manager). False if that is not possible here."""
    if not shutil.which("gio"):
        return False
    code, _ = run(["gio", "trash", "--", str(path)])
    return code == 0 and not Path(path).exists()


def delete(root, slug, remove_folder, run, home=None, system_trash=True):
    """Move the project's card to _local/papelera/ and forget its route. The repo folder, if asked, goes to the
    system trash (or to _local/papelera/ when this computer has none)."""
    root = Path(root)
    info = delete_info(root, slug, run, home)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    trash = root / "_local" / "papelera"
    trash.mkdir(parents=True, exist_ok=True, mode=0o700)
    moved = []
    if remove_folder:
        if not info["canMoveRepo"]:
            raise ProjectError(400, "esa carpeta no está dentro de las ubicaciones permitidas: no la toco")
        if system_trash and _to_system_trash(info["repo"], run):
            moved.append("papelera del sistema: " + info["repo"])
        else:
            dest = trash / f"repo-{slug}-{stamp}"
            shutil.move(info["repo"], dest)
            moved.append(str(dest))
    dest = trash / f"proyecto-{slug}-{stamp}"
    shutil.move(str(root / "proyectos" / slug), dest)
    moved.append(str(dest))
    _unregister(root, slug)
    return {"slug": slug, "moved": moved, "papelera": str(trash)}
