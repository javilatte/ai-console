#!/usr/bin/env python3
"""Cliente de sincronización de conocimiento. Sin dependencias, solo HTTPS.

    python3 -I _tools/cliente.py enroll --url https://consola.example
    python3 -I _tools/cliente.py status
    python3 -I _tools/cliente.py pull [--dry-run]     al empezar la sesión
    python3 -I _tools/cliente.py push [--dry-run]     al cerrar (solo equipo propio)
    python3 -I _tools/cliente.py sync [--dry-run]     bajar y, si es propio, subir
        --sin-preguntar (en pull, push y sync): para los hooks de sesión, nunca espera respuesta
    python3 -I _tools/cliente.py propose --titulo "..." --motivo "..." ruta/destino.md [...]
    python3 -I _tools/cliente.py approve              equipo de empresa: aprobar candidatas una a una
    python3 -I _tools/cliente.py idea add --titulo "..." --texto "..." [--proyecto slug]
                                                      (en empresa, sin proyecto: candidata para approve)
    python3 -I _tools/cliente.py skills [buscar texto] catálogo local, sin cargar ninguna skill
    python3 -I _tools/cliente.py skill get <id>       bajar una skill entera, solo cuando lo digas

Lo que viaja es conocimiento generado en proyectos, nunca el proyecto ni su código.
Un equipo de empresa lee común y personal y no escribe nada: sus notas candidatas
quedan en cola local y solo cruza la lección genérica que apruebes a mano, como
propuesta sin revisar. Sin conexión, todo se encola en _local/ y se vacía al volver.
El token lo tecleas tú al enrolar; queda en _local/cliente-credenciales.json (0600),
fuera de todo lo sincronizado, y nunca se imprime.
"""
import unicodedata
import argparse
import getpass
import hashlib
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

def ascii_fold(text):
    """Lowercase without accents, so a name from «Genérica» reads generica, not gen-rica."""
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


EDIT_SUFFIXES = {".md"}  # only Markdown travels, as on the server
NEVER_DIRS = {"_local", "_propuestas", ".git", "skills"}  # skills travel as a catalogue, not as files
MAX_FILE = 1_000_000
CLIENT_VERSION = "cliente/2"
BATCH = 100  # paths per download call
# A pull that would delete more than this share of what is tracked (and more than a handful) stops
# and asks for --borrar: an empty manifest from a misconfigured console must not empty the folder.
MASS_DELETE_SHARE = 0.2
MASS_DELETE_MIN = 5


class Offline(Exception):
    pass


class Refused(Exception):
    def __init__(self, status, data):
        super().__init__(data.get("error", f"HTTP {status}"))
        self.status, self.data = status, data


def sha(data):
    return hashlib.sha256(data).hexdigest()


def empresa_path(rel):
    parts = rel.lower().split("/")  # on a Mac or Windows, Empresa and empresa are one folder
    return parts[:2] in (["proyectos", "empresa"], ["documentos", "entrada"]) or \
        (len(parts) >= 4 and parts[0] == "proyectos" and parts[2:4] == ["documentacion", "entrada"])


def syncable_local(rel):
    """What this client would even consider sending: knowledge files, never code or empresa."""
    parts = rel.split("/")
    if any(p.startswith(".") for p in parts) or parts[0].lower() in NEVER_DIRS:
        return False
    if empresa_path(rel):
        return False
    return Path(parts[-1]).suffix in EDIT_SUFFIXES


def plain_rel(rel):
    """True for a path the console may hand this client: relative, no '..', nothing hidden, Markdown."""
    if not isinstance(rel, str) or not rel or "\0" in rel or "\\" in rel or rel.startswith("/") \
            or re.match(r"^[A-Za-z]:", rel):
        return False
    parts = rel.split("/")
    if any(p in ("", ".", "..") or p.startswith(".") for p in parts):
        return False
    return Path(parts[-1]).suffix in EDIT_SUFFIXES


def tty_confirm(question):
    """The owner's answer, read from the terminal itself, never from stdin.

    An agent running this script can pipe 'sí' into stdin; it cannot type at /dev/tty.
    Without a terminal there is no approval, and nothing crosses."""
    try:
        with open("/dev/tty", "r+", encoding="utf-8") as tty:
            tty.write(question)
            tty.flush()
            return tty.readline().strip().lower()
    except OSError:
        raise Refused(0, {"error": "aprobar necesita que respondas tú en un terminal; no ha cruzado nada"})


class HttpTransport:
    """HTTPS to the console. The token travels in the header, never in a URL or a log."""

    def __init__(self, url, token, timeout=20):
        self.url = url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.session_id = None  # sent as X-Sync-Session, never in a URL

    def request(self, method, path, query=None, body=None):
        url = self.url + path
        if query:
            url += "?" + urllib.parse.urlencode(query)
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        headers = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json",
                   "User-Agent": "ai-console-cliente/1"}
        if self.session_id:
            headers["X-Sync-Session"] = self.session_id
        request = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.status, json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"{}")
            except ValueError:
                return e.code, {"error": e.reason}
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise Offline(str(e))


class Client:
    """One replica: the folder, its base state and its offline queue, all under _local/."""

    def __init__(self, root, transport=None, ask=None, say=print, confirm=None):
        self.root = Path(root).resolve()
        self.local = self.root / "_local"
        self.transport = transport
        self.ask = ask or (lambda question: input(question).strip().lower())
        self.confirm = confirm or tty_confirm  # what crosses from work: only the owner, at a terminal
        self.say = say

    # ----- state on disk (never synced) -----

    def _read_json(self, name, default):
        try:
            return json.loads((self.local / name).read_text())
        except (OSError, ValueError):
            return default

    def _write_json(self, name, data, private=False):
        self.local.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.local / f".{name}.{secrets.token_hex(4)}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600 if private else 0o644)
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, self.local / name)
        if private:
            os.chmod(self.local / name, 0o600)

    @property
    def config(self):
        return self._read_json("cliente.json", {})

    @property
    def state(self):
        state = self._read_json("cliente-estado.json",
                                {"base": {}, "queue": [], "candidates": [], "conflicts": []})
        state.setdefault("readonly", [])  # the product's files: read here, changed by proposal only
        return state

    def _save_state(self, state):
        self._write_json("cliente-estado.json", state)

    def _transport(self):
        if self.transport is not None:
            return self.transport
        config = self.config
        token = self._read_json("cliente-credenciales.json", {}).get("token", "")
        if not config.get("url") or not token:
            raise Refused(0, {"error": "este equipo no está enrolado: ejecuta cliente.py enroll --url <consola>"})
        self.transport = HttpTransport(config["url"], token)
        return self.transport

    def _open(self):
        """One session per run of the client: the console sees it live and can cut it at once."""
        transport = self._transport()
        transport.session_id = None
        status, data = transport.request("POST", "/api/sync/session", body={"client_version": CLIENT_VERSION})
        if status != 200:
            raise Refused(status, data)
        transport.session_id = data["session_id"]
        return data

    def close(self, summary=""):
        """End the session, if one is open. Offline it just expires on the console."""
        transport = self.transport
        if transport is None or not getattr(transport, "session_id", None):
            return
        try:
            transport.request("POST", "/api/sync/session/end", body={"summary": summary[:200]})
        except Offline:
            pass
        transport.session_id = None

    def call(self, method, path, query=None, body=None):
        transport = self._transport()
        if not getattr(transport, "session_id", None):
            self._open()
        status, data = transport.request(method, path, query, body)
        if status == 401 and "sesión" in str(data.get("error", "")):
            self._open()  # it expired between calls: one new session, then the answer stands
            status, data = transport.request(method, path, query, body)
        if status >= 400 and status != 409:
            raise Refused(status, data)
        return status, data

    # ----- enrolment -----

    def enroll(self, url, token):
        transport = HttpTransport(url, token)
        self.transport = transport
        data = self._open()
        self._write_json("cliente.json", {"url": url.rstrip("/"), "device": data["device"],
                                          "profile": data["profile"], "scopes": data["scopes"]})
        self._write_json("cliente-credenciales.json", {"token": token}, private=True)
        self._write_scope_note(data)
        self.close("enroll")
        return data

    def _write_scope_note(self, session):
        profile = session.get("profile") or self.config.get("profile", "?")
        lines = ["# Alcance de este equipo", "",
                 f"Dispositivo: {session.get('device') or self.config.get('device', '?')} (perfil {profile}).",
                 "Ámbitos que baja: común y personal (conocimiento, nunca código)."]
        if profile == "empresa":
            lines += ["Este equipo no escribe nada en la consola personal.",
                      "Lo de empresa vive solo aquí y nunca sube, ni como propuesta.",
                      "Solo una lección genérica aprobada a mano cruza, como propuesta sin revisar."]
        else:
            lines += ["Este equipo lee y escribe común y personal."]
        lines += ["", "Skills: el catálogo está en `_local/catalogo-skills.jsonl` (una línea por skill,",
                  "para buscar con grep y recomendar). No lo cargues entero en contexto;",
                  "baja una skill concreta solo cuando el dueño lo diga: cliente.py skill get <id>."]
        self.local.mkdir(parents=True, exist_ok=True)
        (self.local / "alcance.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # ----- local scan -----

    def local_files(self):
        """{path: sha} of syncable knowledge here, plus what was ignored and why it matters."""
        found, ignored = {}, []
        for dirpath, dirnames, filenames in os.walk(self.root):
            base = Path(dirpath)
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in NEVER_DIRS
                           and not (base / d).is_symlink()]
            for name in filenames:
                path = base / name
                rel = path.relative_to(self.root).as_posix()
                if path.is_symlink() or not syncable_local(rel):
                    if not rel.startswith(("skills/", "_local/", "_propuestas/")) and not name.startswith("."):
                        ignored.append(rel)
                    continue
                if path.stat().st_size > MAX_FILE:
                    ignored.append(rel)
                    continue
                found[rel] = sha(path.read_bytes())
        return found, sorted(ignored)

    def _target(self, rel):
        """Where a path from the console lands here, or Refused: never outside the folder,
        never through a link, never into _local or a hidden folder, whatever the console says."""
        if not plain_rel(rel) or rel.split("/")[0].lower() == "_local":
            raise Refused(0, {"error": f"la consola mandó una ruta no válida: {rel!r}"})
        probe = self.root
        for part in rel.split("/"):
            probe = probe / part
            if probe.is_symlink():
                raise Refused(0, {"error": f"la ruta pasa por un enlace en este equipo: {rel}"})
        target = (self.root / rel).resolve()
        if self.root not in target.parents:
            raise Refused(0, {"error": f"la ruta sale de la carpeta: {rel}"})
        return target

    def _write_local(self, rel, content):
        target = self._target(rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.{secrets.token_hex(4)}.tmp")
        tmp.write_text(content, encoding="utf-8")
        os.replace(tmp, target)

    # ----- catalogue: know what exists, load whole only on demand -----

    def _save_catalogue(self, skills):
        self.local.mkdir(parents=True, exist_ok=True)
        lines = [json.dumps(s, ensure_ascii=False) for s in skills]
        (self.local / "catalogo-skills.jsonl").write_text("\n".join(lines) + ("\n" if lines else ""),
                                                         encoding="utf-8")
        return len(skills)

    def catalogue(self):
        try:
            return [json.loads(line) for line in
                    (self.local / "catalogo-skills.jsonl").read_text().splitlines() if line.strip()]
        except (OSError, ValueError):
            return []

    def skill_get(self, skill_id):
        _, data = self.call("GET", "/api/sync/skill", query={"id": skill_id})
        for f in data["files"]:
            if f["path"].startswith("skills/"):
                self._write_local(f["path"], f["content"])
        return [f["path"] for f in data["files"]]

    # ----- pull: remote wins only where local did not move -----

    def pull(self, dry_run=False, allow_deletes=False):
        _, manifest = self.call("GET", "/api/sync/manifest")
        state = self.state
        base = dict(state["base"])
        local, _ = self.local_files()
        rejected = sorted(f["path"] for f in manifest["files"] if not plain_rel(f["path"]) or not syncable_local(f["path"]))
        remote = {f["path"]: f for f in manifest["files"] if f["path"] not in rejected}
        report = {"downloaded": [], "conflicts": [], "deleted": [], "unchanged": 0, "rejected": rejected}
        gone = [rel for rel in set(base) - set(remote) if local.get(rel) == base.get(rel)]
        if not allow_deletes and len(gone) > MASS_DELETE_MIN and len(gone) > MASS_DELETE_SHARE * len(base):
            report["deletions_held"] = len(gone)
            report["aviso"] = (f"La consola ya no tiene {len(gone)} de {len(base)} archivos. No se ha borrado "
                               "nada: si es lo que querías, repite con --borrar.")
        for rel, entry in sorted(remote.items()):
            if local.get(rel) == entry["sha"]:
                base[rel] = entry["sha"]
                report["unchanged"] += 1
            elif local.get(rel) == base.get(rel) or (rel not in local and rel not in base):
                report["downloaded"].append(rel)
            else:
                report["conflicts"].append(rel)
        if not dry_run:
            for rel, got in self._download(report["downloaded"] + report["conflicts"]).items():
                if rel in report["downloaded"]:
                    self._write_local(rel, got["content"])
                    base[rel] = got["sha"]
                else:
                    self._target(rel)  # a valid path, checked before it names a folder
                    copy = self.root / "_propuestas" / f"conflicto-{rel.replace('/', '__')}" / rel
                    copy.parent.mkdir(parents=True, exist_ok=True)
                    copy.write_text(got["content"], encoding="utf-8")
        for rel in sorted(set(base) - set(remote)):
            if local.get(rel) == base.get(rel):
                if "deletions_held" in report:
                    continue
                report["deleted"].append(rel)
                if not dry_run:
                    self._target(rel).unlink(missing_ok=True)
                    del base[rel]
            elif rel in local:
                report["conflicts"].append(rel)
            else:
                base.pop(rel, None)
        if not dry_run:
            state["base"] = base
            state["readonly"] = sorted(f["path"] for f in manifest["files"]
                                       if f.get("layer") == "producto" and f["path"] in remote)
            state["conflicts"] = sorted(set(report["conflicts"]))
            self._save_state(state)
            report["skills"] = self._save_catalogue(manifest.get("skills", []))
            self._write_scope_note({})
        return report

    def _download(self, paths):
        """{path: file} in batches: a first pull is a handful of calls, not hundreds."""
        out, todo = {}, list(paths)
        while todo:
            chunk, todo = todo[:BATCH], todo[BATCH:]
            _, data = self.call("POST", "/api/sync/files", body={"paths": chunk})
            for f in data["files"]:
                if f["path"] in chunk:
                    out[f["path"]] = f
            todo = list(data.get("more") or []) + todo
            if data.get("more") and not data["files"]:
                raise Refused(0, {"error": "la consola no devuelve archivos; para y revisa"})
        return out

    # ----- push: own devices only; a conflict becomes a proposal, never an overwrite -----

    def _pending_changes(self, state):
        local, ignored = self.local_files()
        base = state["base"]
        readonly = set(state.get("readonly", []))
        changes = []
        for rel in sorted(set(local) | set(base)):
            if local.get(rel) == base.get(rel):
                continue
            if rel in readonly:
                ignored.append(rel)  # a product file: propose the change, it does not push
                continue
            content = (self.root / rel).read_text(encoding="utf-8") if rel in local else None
            changes.append({"path": rel, "base_sha": base.get(rel), "content": content})
        return changes, ignored

    def push(self, dry_run=False, only=None):
        if self.config.get("profile") == "empresa":
            return {"refused": "equipo de empresa: no escribe nada en la consola", "results": []}
        state = self.state
        changes, ignored = self._pending_changes(state)
        if only is not None:
            changes = [c for c in changes if c["path"] == only]
        report = {"results": [], "ignored": ignored, "queued": False}
        if dry_run or not changes:
            report["would_push"] = [c["path"] for c in changes]
            return report
        for start in range(0, len(changes), 100):
            batch = changes[start:start + 100]
            key = "cliente-" + sha(json.dumps(batch, sort_keys=True).encode())[:32]
            try:
                _, data = self.call("POST", "/api/sync/changes",
                                    body={"idempotency_key": key, "changes": batch})
            except Offline:
                state = self.state
                if not any(q["key"] == key for q in state["queue"]):
                    state["queue"].append({"kind": "changes", "key": key,
                                           "body": {"idempotency_key": key, "changes": batch}})
                    self._save_state(state)
                report["queued"] = True
                return report
            report["results"] += self._absorb(state, batch, data)
            state = self.state
        return report

    def _absorb(self, state, batch, data):
        """Fold a batch answer into the base state; ask about unknown projects, propose conflicts."""
        by_path = {c["path"]: c for c in batch}
        out = []
        base_updates, base_deletes, queued = {}, [], []
        for result in data.get("results", []):
            rel, kind = result["path"], result["result"]
            if kind in ("created", "updated"):
                base_updates[rel] = result["sha"]
            elif kind == "deleted":
                base_deletes.append(rel)
            elif kind == "ask":
                answer = self.ask(f"¿El proyecto «{result['project']}» es personal o de empresa? "
                                  "Su conocimiento solo sube si es personal. [personal/empresa] ")
                if answer in ("personal", "empresa"):
                    self.call("POST", "/api/sync/projects/decide",
                              body={"slug": result["project"], "scope": answer})
                    result = {**result, "result": f"decidido-{answer}"}
                    if answer == "personal":
                        retry = self.push(only=rel)
                        out += retry["results"]
                else:
                    result = {**result, "result": "sin-respuesta"}
            elif kind == "conflict":
                local = by_path[rel]["content"]
                if local is not None:
                    key = "conflicto-" + sha((rel + local).encode())[:32]
                    try:
                        self.call("POST", "/api/sync/proposals", body={
                            "idempotency_key": key, "title": f"Conflicto en {rel}",
                            "reason": "cambió en los dos sitios; la versión local espera revisión, nada se ha pisado",
                            "files": [{"path": rel, "content": local}]})
                        result = {**result, "result": "conflicto-propuesto"}
                    except Offline:
                        queued.append({"kind": "proposals", "key": key, "body": {
                            "idempotency_key": key, "title": f"Conflicto en {rel}",
                            "reason": "conflicto sin conexión", "files": [{"path": rel, "content": local}]}})
            out.append(result)
        fresh = self.state  # a nested retry may have saved newer state meanwhile; never clobber it
        fresh["base"].update(base_updates)
        for rel in base_deletes:
            fresh["base"].pop(rel, None)
        fresh["queue"] += [q for q in queued if not any(x["key"] == q["key"] for x in fresh["queue"])]
        self._save_state(fresh)
        return out

    # ----- offline queue -----

    def flush_queue(self):
        sent = []
        while True:
            state = self.state
            if not state["queue"]:
                break
            item = state["queue"][0]
            path = {"changes": "/api/sync/changes", "proposals": "/api/sync/proposals",
                    "ideas": "/api/sync/ideas"}[item["kind"]]
            try:
                _, data = self.call("POST", path, body=item["body"])
            except Offline:
                break
            state = self.state
            state["queue"] = state["queue"][1:]
            self._save_state(state)
            if item["kind"] == "changes":
                self._absorb(self.state, item["body"]["changes"], data)
            sent.append(item["kind"])
        return {"sent": sent, "kept": len(self.state["queue"])}

    def sync(self, dry_run=False, allow_deletes=False):
        report = {"pull": self.pull(dry_run=dry_run, allow_deletes=allow_deletes)}
        if not dry_run:
            report["queue"] = self.flush_queue()
        if self.config.get("profile") != "empresa":
            report["push"] = self.push(dry_run=dry_run)
        return report

    # ----- proposals and candidates -----

    def propose(self, title, reason, files):
        """files: [(destination path, content)]. Own: upload now. Empresa: local candidate."""
        body = {"idempotency_key": "propuesta-" + sha(json.dumps(
                    [title, files], sort_keys=True).encode())[:32],
                "title": title, "reason": reason,
                "files": [{"path": rel, "content": content} for rel, content in files]}
        if self.config.get("profile") == "empresa":
            state = self.state
            state["candidates"].append({"title": title, "reason": reason, "body": body,
                                        "t": int(time.time()), "approved": False})
            self._save_state(state)
            return {"queued_local": True, "candidates": len(state["candidates"])}
        try:
            _, data = self.call("POST", "/api/sync/proposals", body=body)
            return data
        except Offline:
            state = self.state
            state["queue"].append({"kind": "proposals", "key": body["idempotency_key"], "body": body})
            self._save_state(state)
            return {"queued_offline": True}

    def approve(self):
        """Company device: show each candidate and ask. Only an explicit yes crosses."""
        state = self.state
        sent, kept = [], []
        for candidate in state["candidates"]:
            paths = ", ".join(f["path"] for f in candidate["body"]["files"])
            self.say(f"Candidata: {candidate['title']} ({paths}) — {candidate['reason']}")
            for f in candidate["body"]["files"]:
                self.say(f"--- {f['path']} (entero) ---")
                self.say(f["content"])  # whole: what is approved is exactly what is seen
            answer = self.confirm("¿Es genérica, sin ningún detalle interno, y la apruebas para subirla "
                                  "como propuesta sin revisar? [sí/no] ")
            if answer in ("sí", "si", "s", "yes"):
                try:
                    _, data = self.call("POST", "/api/sync/proposals", body=candidate["body"])
                    sent.append(data.get("name", candidate["title"]))
                except Offline:
                    state["queue"].append({"kind": "proposals",
                                           "key": candidate["body"]["idempotency_key"],
                                           "body": candidate["body"]})
                    sent.append(candidate["title"] + " (en cola sin conexión)")
            else:
                kept.append(candidate)
        state["candidates"] = kept
        self._save_state(state)
        return {"sent": sent, "kept": len(kept)}

    # ----- ideas -----

    def idea_add(self, title, text, project=None):
        """Own device: the idea is saved on the console. Company device: with a project it stays
        here; without one it becomes a candidate that crosses only through approve()."""
        if self.config.get("profile") == "empresa" and not project:
            slug = re.sub(r"[^a-z0-9]+", "-", ascii_fold(title)).strip("-")[:48] or "idea"
            rel = f"ideas/{time.strftime('%Y-%m-%d')}-{slug}.md"
            content = "\n".join(["---", f"titulo: {title}", "estado: nueva", "ambito: comun",
                                 f"origen: {self.config.get('device', '?')} (empresa)",
                                 f"fecha: {time.strftime('%Y-%m-%d')}", "---", "", f"# {title}", "",
                                 text.strip(), ""])
            queued = self.propose(f"Idea: {title}", "idea genérica capturada en el equipo de empresa",
                                  [(rel, content)])
            return {**queued, "aviso": "queda como candidata en este equipo; solo cruza si la apruebas con approve"}
        if self.config.get("profile") == "empresa":
            folder = self.local / "ideas-empresa"
            folder.mkdir(parents=True, exist_ok=True)
            slug = re.sub(r"[^a-z0-9]+", "-", ascii_fold(title)).strip("-")[:48] or "idea"
            path = folder / f"{time.strftime('%Y-%m-%d')}-{slug}.md"
            path.write_text(f"# {title}\n\n{text}\n", encoding="utf-8")
            return {"local_only": str(path.relative_to(self.root)),
                    "aviso": "idea de empresa: se queda en este equipo y no sube"}
        body = {"idempotency_key": "idea-" + sha((title + text).encode())[:32],
                "title": title, "text": text, "project": project or ""}
        try:
            _, data = self.call("POST", "/api/sync/ideas", body=body)
            return data
        except Offline:
            state = self.state
            state["queue"].append({"kind": "ideas", "key": body["idempotency_key"], "body": body})
            self._save_state(state)
            return {"queued_offline": True}

    # ----- status -----

    def status(self):
        state = self.state
        changes, ignored = self._pending_changes(state)
        return {"device": self.config.get("device"), "profile": self.config.get("profile"),
                "url": self.config.get("url"), "tracked": len(state["base"]),
                "local_changes": [c["path"] for c in changes], "ignored": ignored,
                "queued": len(state["queue"]), "candidates": len(state["candidates"]),
                "conflicts": state.get("conflicts", []), "skills_catalogued": len(self.catalogue())}


def _print_report(report):
    print(json.dumps(report, ensure_ascii=False, indent=1))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Cliente de sincronización de conocimiento (sin dependencias)")
    parser.add_argument("--root", default=os.environ.get("AICONSOLE_HOME") or ".",
                        help="carpeta del dueño (réplica local)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    enroll = sub.add_parser("enroll", help="dar de alta este equipo (el token lo tecleas tú)")
    enroll.add_argument("--url", required=True)
    for name in ("status", "pull", "push", "sync", "approve"):
        p = sub.add_parser(name)
        if name in ("pull", "push", "sync"):
            p.add_argument("--dry-run", action="store_true")
            p.add_argument("--sin-preguntar", action="store_true",
                           help="para los hooks: no pregunta nada; un proyecto nuevo no sube y espera en el panel")
        if name in ("pull", "sync"):
            p.add_argument("--borrar", action="store_true",
                           help="aceptar que la consola ha quitado muchos archivos y borrarlos aquí")
    propose = sub.add_parser("propose", help="proponer conocimiento para revisar en la consola")
    propose.add_argument("--titulo", required=True)
    propose.add_argument("--motivo", default="")
    propose.add_argument("--texto", help="contenido, si no se leen archivos")
    propose.add_argument("--destino", help="ruta destino del --texto")
    propose.add_argument("files", nargs="*")
    idea = sub.add_parser("idea", help="capturar una idea")
    idea_sub = idea.add_subparsers(dest="idea_cmd", required=True)
    add = idea_sub.add_parser("add")
    add.add_argument("--titulo", required=True)
    add.add_argument("--texto", required=True)
    add.add_argument("--proyecto")
    skills = sub.add_parser("skills", help="catálogo local de skills (buscar sin cargar ninguna)")
    skills.add_argument("buscar", nargs="*")
    skill = sub.add_parser("skill", help="bajar una skill entera, solo cuando lo digas")
    skill.add_argument("skill_cmd", choices=["get"])
    skill.add_argument("id")
    args = parser.parse_args(argv)
    quiet = getattr(args, "sin_preguntar", False)
    client = Client(args.root, ask=(lambda question: "") if quiet else None)
    try:
        return _run(client, args, parser)
    finally:
        client.close(args.cmd)


def _run(client, args, parser):
    try:
        if args.cmd == "enroll":
            token = getpass.getpass("Token del dispositivo (no se muestra): ").strip()
            data = client.enroll(args.url, token)
            print(f"Equipo «{data['device']}» enrolado (perfil {data['profile']}). "
                  f"Ahora: cliente.py pull")
        elif args.cmd == "status":
            _print_report(client.status())
        elif args.cmd == "push":
            _print_report(client.push(dry_run=args.dry_run))
        elif args.cmd in ("pull", "sync"):
            _print_report(getattr(client, args.cmd)(dry_run=args.dry_run, allow_deletes=args.borrar))
        elif args.cmd == "approve":
            _print_report(client.approve())
        elif args.cmd == "propose":
            if args.texto is not None:
                if not args.destino:
                    parser.error("propose --texto necesita --destino")
                files = [(args.destino, args.texto)]
            else:
                files = [(rel, (client.root / rel).read_text(encoding="utf-8")) for rel in args.files]
            _print_report(client.propose(args.titulo, args.motivo, files))
        elif args.cmd == "idea":
            _print_report(client.idea_add(args.titulo, args.texto, args.proyecto))
        elif args.cmd == "skills":
            needle = " ".join(args.buscar).lower()
            for entry in client.catalogue():
                line = f"{entry['id']}: {entry['description']}"
                if not needle or needle in line.lower():
                    print(line)
        elif args.cmd == "skill":
            paths = client.skill_get(args.id)
            print("Skill bajada (solo Markdown): " + ", ".join(paths))
    except Offline:
        print("Sin conexión: lo pendiente queda en cola local y se vacía al volver la red.", file=sys.stderr)
        return 1
    except Refused as e:
        print(f"No se pudo: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
