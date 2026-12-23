"""Logical scopes and device tokens for knowledge sync. Standard library only.

Phase 1 of the client-server plan: no API yet. This module only answers two questions:
which scope a path of the owner's folder belongs to, and whether a device token is valid.

Scopes are logical, defined by paths, so the folder keeps its shape:
  comun     how the owner works; every device may read it, only own devices write it
  personal  projects and the rest; a company device may read it, never write it
  empresa   company material; it lives on the company computer and is never synced

The path alone does not decide a project. The main signal is the project and the device:
a project on the owner's explicit personal list is personal wherever it is opened; an
unknown project started on the company computer is treated as empresa (local, never uploaded);
an unknown project started on an own device is personal. Path rules are the safety net underneath:
empresa paths, _local and hidden names are refused always, and shared knowledge is comun.
When in doubt on a company device, empresa/local wins; nothing uploads on a weak inference.
The flow is one-way: comun and personal may travel to the company computer as reading,
because the owner's personal projects help at work; nothing travels back. A company
device writes nothing to the console, except a generic proposal the owner explicitly
approves locally, by its own endpoint later.
Devices live in _local/portal/dispositivos.json (0600, never synced), next to the portal
users and with the same storage pattern as auth.Users. Only the hash of a token is kept.
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

SCOPES = ("comun", "personal", "empresa")
SYNCABLE = ("comun", "personal")
# Mandatory at enrolment, bound to the token; no silent default. "ideas" is an outside assistant
# (one that runs on someone else's machines): it reads nothing and only proposes new ideas.
PROFILES = ("propio", "empresa", "ideas")
# Only Markdown travels: json, yaml, toml and txt are how code is configured, and the owner's
# folder holds none of them. A subset of server.EDIT_SUFFIXES; a test keeps it so.
EDIT_SUFFIXES = {".md"}
EDIT_NAMES = set()
MAX_FILE = 1_000_000  # mirrors server.MAX_FILE
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")

COMUN_FILES = {"AGENTS.md", "CLAUDE.md", "GEMINI.md", "GLOSSARY.md", "CONTEXT.md"}
COMUN_DIRS = ("flujos", "agentes", "asistentes", "_templates", "_meta")
COMUN_MEMORY = ("trabajo", "escritura", "principios", "seguridad")
COMUN_MD_ONLY = ("skills", "comandos")  # their scripts are code, and code does not sync
NEVER = ("_local", "_propuestas")  # this computer's state, and the review tray (its own endpoint later)


def _parts(rel):
    """The path split into clean parts, or None if it is not a plain relative path."""
    if not isinstance(rel, str) or not rel or "\0" in rel or rel.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", rel):
        return None
    parts = rel.replace("\\", "/").split("/")
    if any(p in ("", ".", "..") for p in parts):
        return None
    return parts


def _editable(parts):
    name = parts[-1]
    return name in EDIT_NAMES or Path(name).suffix in EDIT_SUFFIXES


def project_slug(parts):
    """The slug of proyectos/<slug>/..., or None outside a project."""
    return parts[1] if len(parts) > 2 and parts[0] == "proyectos" else None


def _lower(parts):
    """Folder names compared without case: on a Mac or Windows, Empresa and empresa are one folder."""
    return [p.lower() for p in parts]


def scope_of(rel, device_profile=None, personal_projects=(), empresa_projects=()):
    """'comun', 'personal' or 'empresa' for a folder-relative path, or None if it must never sync.

    No disk access. Hidden names, tool config, non-editable types and the never-synced
    folders come back None; empresa paths come back 'empresa' so callers can tell "yours
    but local" from "not knowledge at all"; neither is syncable.

    A project path is decided by the project and the device, not by the path alone: on the
    owner's personal list it is personal; unknown on a company device it is empresa; unknown
    at home (or with no device in hand, the server's own view) it is personal.
    """
    parts = _parts(rel)
    if parts is None or any(p.startswith(".") for p in parts):
        return None  # .git, .claude, .mcp.json and every other hidden name
    if not _editable(parts):
        return None
    parts = _lower(parts)
    if parts[0] in NEVER:
        return None
    if parts[:2] == ["proyectos", "empresa"] or parts[:2] == ["documentos", "entrada"]:
        return "empresa"
    if len(parts) >= 4 and parts[0] == "proyectos" and parts[2:4] == ["documentacion", "entrada"]:
        return "empresa"
    if len(parts) == 1 and parts[0] in {n.lower() for n in COMUN_FILES}:
        return "comun"
    if parts[0] in COMUN_DIRS:
        return "comun"
    if parts[0] == "memoria" and len(parts) > 2 and parts[1] in COMUN_MEMORY:
        return "comun"
    if parts[0] in COMUN_MD_ONLY:
        return "comun" if parts[-1].endswith(".md") else None
    slug = project_slug(parts)
    if slug is not None:
        empresa_projects = {s.lower() for s in empresa_projects}
        personal_projects = {s.lower() for s in personal_projects}
        if slug in empresa_projects:
            return "empresa"
        if slug in personal_projects:
            return "personal"
        return "empresa" if device_profile == "empresa" else "personal"
    return "personal"  # aprendizaje, documentos, the rest of memoria, and the unknown


def is_syncable(rel, device_profile=None, personal_projects=(), empresa_projects=()):
    return scope_of(rel, device_profile, personal_projects, empresa_projects) in SYNCABLE


def classify_path(root, rel, device_profile=None, personal_projects=(), empresa_projects=()):
    """scope_of plus the disk: no link may carry a path out of the folder or into another scope."""
    parts = _parts(rel)
    if parts is None:
        return None
    root = Path(root).resolve()
    probe = root
    for part in parts:
        probe = probe / part
        if probe.is_symlink():
            return None  # links do not sync, wherever they point (same rule as layers.find)
    target = (root / "/".join(parts)).resolve()
    if target != root and root not in target.parents:
        return None
    if target == root:
        return None
    return scope_of(target.relative_to(root).as_posix(), device_profile, personal_projects, empresa_projects)


def allowed(device, rel, write=False, personal_projects=(), empresa_projects=()):
    """Whether a device record may read (or write) a path. Empresa is refused for everyone.

    A company device reads comun and personal and writes nothing directly: its proposals travel by their
    own endpoint after the owner approves them locally, never as plain changes.
    """
    scope = scope_of(rel, device.get("profile"), personal_projects, empresa_projects)
    if scope not in SYNCABLE or scope not in device.get("scopes", []):
        return False
    if write and device.get("profile") != "propio":
        return False
    return True


def manifest_paths(root, device, registry):
    """Relative paths a device may download: knowledge files only, never project code.

    What travels is the Markdown knowledge folder, not a copy of any project's code, so
    the walk only keeps editable knowledge types the device may read. Hidden folders,
    _local, _propuestas and links are pruned before descending. Skills are pruned too:
    hundreds of third-party SKILL.md files would flood every manifest and every context,
    so skills travel as a light catalogue (skill_catalog) and load whole only on demand.
    """
    root = Path(root).resolve()
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        base = Path(dirpath)
        dirnames[:] = [d for d in dirnames
                       if not d.startswith(".") and d not in NEVER and not (base / d).is_symlink()
                       and not (base == root and d == "skills")]
        for name in filenames:
            rel = (base / name).relative_to(root).as_posix()
            if classify_path(root, rel, device.get("profile"),
                             registry.personal(), registry.empresa()) not in SYNCABLE:
                continue
            if allowed(device, rel, personal_projects=registry.personal(),
                       empresa_projects=registry.empresa()):
                out.append(rel)
    return sorted(out)


# ----- project registry: explicit decisions, and the first-upload question -----

class ProjectRegistry:
    """What the owner has decided about each project, in _local/portal (never synced).

    Three states per slug: personal, empresa, or pending (an upload was attempted and the
    owner has not answered yet). A decision here is the strong signal and beats the device
    default; no decision means the first upload must ask, never guess.
    """

    def __init__(self, folder):
        self.path = Path(folder) / "proyectos.json"
        self.lock = threading.Lock()

    def _load(self):
        if not self.path.exists():
            return {"personal": [], "empresa": [], "pending": []}
        data = json.loads(self.path.read_text())
        return {k: sorted(data.get(k, [])) for k in ("personal", "empresa", "pending")}

    def _save(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.path.with_name(f".proyectos.{secrets.token_hex(4)}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump({k: sorted(v) for k, v in data.items()}, fh, indent=1)
        os.replace(tmp, self.path)

    def personal(self):
        return self._load()["personal"]

    def empresa(self):
        return self._load()["empresa"]

    def pending(self):
        return self._load()["pending"]

    def known(self, slug):
        """'personal', 'empresa', 'pending' or None for a slug."""
        data = self._load()
        for state in ("personal", "empresa", "pending"):
            if slug in data[state]:
                return state
        return None

    @staticmethod
    def _slug(slug):
        slug = (slug or "").strip().lower()
        if not NAME_RE.match(slug) or slug == "empresa":
            raise ValueError("project slug: lowercase letters, digits, - _ . (and never 'empresa')")
        return slug

    def decide(self, slug, scope):
        """Record the owner's answer: this project is personal, or it is empresa."""
        if scope not in ("personal", "empresa"):
            raise ValueError("a project is decided personal or empresa")
        slug = self._slug(slug)
        with self.lock:
            data = self._load()
            for state in data:
                data[state] = [s for s in data[state] if s != slug]
            data[scope].append(slug)
            self._save(data)
        return slug

    def add_personal(self, slug):
        return self.decide(slug, "personal")

    def mark_pending(self, slug):
        """An unknown project tried to upload: remember to ask, upload nothing meanwhile."""
        slug = self._slug(slug)
        with self.lock:
            data = self._load()
            if self.known(slug) is None:
                data["pending"].append(slug)
                self._save(data)
        return slug

    def remove(self, slug):
        with self.lock:
            data = self._load()
            if self.known(slug) is None:
                raise KeyError(slug)
            for state in data:
                data[state] = [s for s in data[state] if s != slug]
            self._save(data)


def upload_decision(rel, device, registry):
    """Gate for the first upload of a project. Returns {action, scope, project}.

    action 'ask' means: do not upload, ask the owner whether the project is personal or
    empresa, and record the answer with registry.decide(). The slug is left pending, so
    retries keep asking instead of slipping through. Known projects and non-project
    paths fall through to the plain permission rules.

    A company device is refused before the registry is even looked at: it writes nothing,
    and the name of a work project must not land on the personal console as a question.
    """
    if device.get("profile") != "propio":
        return {"action": "deny", "scope": None, "project": None}
    parts = _parts(rel)
    slug = project_slug(_lower(parts)) if parts else None
    scope = scope_of(rel, device.get("profile"), registry.personal(), registry.empresa())
    if slug is not None and scope == "personal" and registry.known(slug) in (None, "pending"):
        try:
            registry.mark_pending(slug)
        except ValueError:
            return {"action": "deny", "scope": scope, "project": None}
        return {"action": "ask", "scope": scope, "project": slug}
    if scope in SYNCABLE and allowed(device, rel, write=True,
                                     personal_projects=registry.personal(),
                                     empresa_projects=registry.empresa()):
        return {"action": "allow", "scope": scope, "project": slug}
    return {"action": "deny", "scope": scope, "project": slug}


# ----- devices file -----

def _token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _public(rec):
    return {k: v for k, v in rec.items() if k != "token_hash"}


class Devices:
    """Device registry: one JSON file, 0600, token hashes only, epoch kills open sessions."""

    def __init__(self, folder):
        self.path = Path(folder) / "dispositivos.json"
        self.lock = threading.Lock()

    def _load(self):
        if not self.path.exists():
            return {}
        return json.loads(self.path.read_text()).get("devices", {})

    def _save(self, devices):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.path.with_name(f".dispositivos.{secrets.token_hex(4)}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump({"devices": devices}, fh, indent=1)
        os.replace(tmp, self.path)

    def _find(self, devices, key):
        """A device id, or a unique name, or None."""
        if key in devices:
            return key
        hits = [i for i, r in devices.items() if r["name"] == key]
        return hits[0] if len(hits) == 1 else None

    def list(self):
        return [_public(r) for r in sorted(self._load().values(), key=lambda r: r["name"])]

    def get(self, key):
        devices = self._load()
        found = self._find(devices, key)
        return _public(devices[found]) if found else None

    def create(self, name, profile, scopes=None, ttl_days=None, now=None):
        """Register a device. Returns (public record, token in clear, shown once)."""
        name = (name or "").strip().lower()
        if not NAME_RE.match(name):
            raise ValueError("device name: lowercase letters, digits, - _ . (max 64)")
        if profile not in PROFILES:
            raise ValueError(f"profile is mandatory and must be one of {PROFILES}")
        if profile == "ideas":
            scopes = []  # reads nothing: no manifest, no file, no skill
        else:
            scopes = list(scopes) if scopes is not None else ["comun", "personal"]  # both read both; only propio writes
        if profile != "ideas" and (not scopes or any(s not in SYNCABLE for s in scopes)):
            raise ValueError(f"scopes must be a non-empty subset of {SYNCABLE}; empresa never syncs")
        now = int(time.time() if now is None else now)
        with self.lock:
            devices = self._load()
            if any(r["name"] == name for r in devices.values()):
                raise ValueError(f"{name} already exists")
            device_id = secrets.token_hex(8)
            token = f"{device_id}.{secrets.token_urlsafe(32)}"
            rec = {
                "id": device_id, "name": name, "profile": profile, "scopes": scopes,
                "token_hash": _token_hash(token), "created": now,
                "expires": now + ttl_days * 86400 if ttl_days else None,
                "last_seen": None, "disabled": False, "revoked": False, "epoch": 0,
            }
            devices[device_id] = rec
            self._save(devices)
        return _public(rec), token

    def authenticate(self, token, now=None):
        """The public record for a valid token, or None. Updates last_seen on success."""
        if not isinstance(token, str) or "." not in token:
            return None
        device_id = token.split(".", 1)[0]
        now = int(time.time() if now is None else now)
        with self.lock:
            devices = self._load()
            rec = devices.get(device_id)
            if not rec or rec["disabled"] or rec["revoked"] or not rec["token_hash"]:
                return None
            if rec["expires"] is not None and now >= rec["expires"]:
                return None
            if not hmac.compare_digest(_token_hash(token), rec["token_hash"]):
                return None
            rec["last_seen"] = now
            self._save(devices)
            return _public(rec)

    def epoch_of(self, key):
        """Current epoch, so a session opened earlier can tell it has been cut off."""
        rec = self.get(key)
        return rec["epoch"] if rec else None

    def _mutate(self, key, change):
        with self.lock:
            devices = self._load()
            found = self._find(devices, key)
            if not found:
                raise KeyError(key)
            out = change(devices[found])
            self._save(devices)
            return out

    def rotate(self, key):
        """New token, shown once; the old one and every open session die (epoch + 1)."""
        def change(rec):
            token = f"{rec['id']}.{secrets.token_urlsafe(32)}"
            rec.update({"token_hash": _token_hash(token), "revoked": False, "epoch": rec["epoch"] + 1})
            return _public(rec), token
        return self._mutate(key, change)

    def revoke(self, key):
        """Kill the token now. The device stays registered so its history keeps a name."""
        def change(rec):
            rec.update({"token_hash": None, "revoked": True, "epoch": rec["epoch"] + 1})
            return _public(rec)
        return self._mutate(key, change)

    def set_disabled(self, key, disabled):
        def change(rec):
            rec["disabled"] = bool(disabled)
            if disabled:
                rec["epoch"] += 1  # open sessions end at once
            return _public(rec)
        return self._mutate(key, change)

    def set_expiry(self, key, ttl_days, now=None):
        now = int(time.time() if now is None else now)
        def change(rec):
            rec["expires"] = now + ttl_days * 86400 if ttl_days else None
            return _public(rec)
        return self._mutate(key, change)

    def remove(self, key):
        with self.lock:
            devices = self._load()
            found = self._find(devices, key)
            if not found:
                raise KeyError(key)
            del devices[found]
            self._save(devices)


# ----- skills catalogue: know what exists, load whole only when the owner says so -----

def _frontmatter(text):
    """The flat name/description fields of a SKILL.md frontmatter block, folded lines joined."""
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    fields, key = {}, None
    for line in text[3:end].splitlines():
        match = re.match(r"^([A-Za-z_-]+):\s*(.*)$", line)
        if match:
            key = match.group(1)
            fields[key] = match.group(2).strip().strip("\"'")
            if fields[key] in (">", ">-", "|", "|-"):
                fields[key] = ""
        elif key and line.startswith((" ", "\t")) and line.strip():
            fields[key] = f"{fields[key]} {line.strip()}".strip()
    return fields


def _one_line(text, limit=240):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rsplit(" ", 1)[0] + "…"


def skill_catalog(root):
    """One light line per skill: name, what it does, when it helps. Never the skill itself.

    The AI reading this can recommend a skill without paying its whole text in context;
    the full skill is fetched on demand (skill_files) only when the owner says to use it.
    Third-party skills (a SOURCE.md above them) are one line each, like the owner's own.
    """
    root = Path(root).resolve()
    base = root / "skills"
    if not base.is_dir() or base.is_symlink():
        return []
    active_ecc = set()
    activas = base / "ecc" / "ACTIVAS"
    if activas.is_file() and not activas.is_symlink():
        active_ecc = {line.strip() for line in activas.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()}
    out = []
    for dirpath, dirnames, filenames in os.walk(base):
        here = Path(dirpath)
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and not (here / d).is_symlink())
        if "SKILL.md" not in filenames or (here / "SKILL.md").is_symlink():
            continue
        rel = here.relative_to(root).as_posix()
        try:
            data = (here / "SKILL.md").read_bytes()
        except OSError:
            continue
        fields = _frontmatter(data[:8192].decode("utf-8", errors="replace"))
        description = _one_line(fields.get("description", ""))
        when = ""
        match = re.search(r"(?i)\buse (?:when|for|to)\b[^.]*\.?", description)
        if match:
            when = _one_line(match.group(0), 160)
        third = any((p / "SOURCE.md").exists() for p in here.parents if p != root and root in p.parents)
        name = fields.get("name") or here.name
        out.append({
            "id": rel[len("skills/"):], "name": name, "description": description, "when": when,
            "path": f"{rel}/SKILL.md", "sha": hashlib.sha256(data).hexdigest(), "size": len(data),
            "third_party": third,
            "active": name in active_ecc if rel.startswith("skills/ecc/") else True,
        })
    return sorted(out, key=lambda s: s["id"])


def skill_files(root, skill_id):
    """Relative .md paths of one skill, for the on-demand download. [] if it is not a skill.

    Only Markdown travels, as everywhere in sync: a skill's scripts are code and stay put.
    """
    parts = _parts(skill_id)
    if parts is None or any(p.startswith(".") for p in parts):
        return []
    root = Path(root).resolve()
    base = root / "skills" / "/".join(parts)
    if base.is_symlink() or not (base / "SKILL.md").is_file() or (base / "SKILL.md").is_symlink():
        return []
    out = []
    for dirpath, dirnames, filenames in os.walk(base):
        here = Path(dirpath)
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and not (here / d).is_symlink())
        for name in sorted(filenames):
            if name.endswith(".md") and not (here / name).is_symlink():
                out.append((here / name).relative_to(root).as_posix())
    return sorted(out, key=lambda p: (not p.endswith("/SKILL.md"), p))


# ----- activity log: what each device did, without contents or tokens -----

class ActivityLog:
    """JSON lines in _local/portal/actividad.log (0600), rotated by size, one generation kept."""

    MAX_BYTES = 1_000_000

    def __init__(self, folder, max_bytes=None):
        self.path = Path(folder) / "actividad.log"
        self.max_bytes = max_bytes or self.MAX_BYTES
        self.lock = threading.Lock()

    def write(self, event, device="", ip="", **extra):
        line = json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "event": event,
                           "device": str(device)[:64], "ip": str(ip)[:64], **extra},
                          ensure_ascii=False)
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            try:
                if self.path.stat().st_size + len(line) + 1 > self.max_bytes:
                    os.replace(self.path, self.path.with_name(self.path.name + ".1"))
            except OSError:
                pass
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a") as fh:
                fh.write(line + "\n")

    def read(self, limit=200):
        """The last entries, oldest first, for the device panel later. Broken lines are skipped."""
        try:
            lines = self.path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []
        out = []
        for line in lines[-limit:]:
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
        return out
