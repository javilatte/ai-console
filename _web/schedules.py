"""Scheduled prompts: a console that opens by itself at a set time, does the task and leaves a report.

Runs where the consoles run (the runner, or the single computer). The list lives in _local/programadas.json, which
is per computer and never synced. A run opens an unattended Claude console in the sandbox; Claude writes the report
as one HTML file into _propuestas/programadas/<id>/<date>/ (the only place a console may write besides its project),
and this module turns it into a PDF with headless Chrome, outside the sandbox, with the network switched off.
"""
import base64
import json
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import artifacts as artifacts_mod

SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
ID_RE = re.compile(r"^[a-f0-9]{10}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MAX_ITEMS = 40
MAX_PROMPT = 4000
GRACE = 3 * 3600        # a run missed by more than this (computer off) is skipped, not run late
SETTLE = 20             # seconds the report must stay unchanged before it counts as finished
LIMIT = 25 * 60         # a run that has not produced a report by then is given up
CHUNK = 600_000         # the runner link carries 1 MiB per message
REPORT = "informe.html"
PDF = "informe.pdf"
PAGE = "artifact"      # folder of the run where a page for an artifact is delivered
DONE = "listo.txt"      # Claude creates it last, so the run knows every file is written
QUIET = 120             # no marker: the run is over when no file has changed for this long
NAME_RE = re.compile(r"^[A-Za-z0-9áéíóúñÁÉÍÓÚÑ_][A-Za-z0-9áéíóúñÁÉÍÓÚÑ _.\-]{0,99}$")
MAX_FILES = 60
KEEP_DEFAULT = 7        # days a run's files stay; 0 keeps them forever
PURGE_EVERY = 3600
DAYS = "lun mar mié jue vie sáb dom".split()


class ScheduleError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def chrome_binary():
    for name in ("google-chrome", "chromium", "chromium-browser", "google-chrome-stable"):
        found = shutil.which(name)
        if found:
            return found
    return None


def make_pdf(html_path, pdf_path, chrome=None, timeout=90):
    """HTML -> PDF with headless Chrome: no scripts (stripped first), no network, a throwaway profile."""
    chrome = chrome or chrome_binary()
    if not chrome:
        raise ScheduleError(409, "no hay Chrome ni Chromium para hacer el PDF")
    text = Path(html_path).read_text(encoding="utf-8", errors="replace")
    text = re.sub(r"<script\b.*?</script\s*>", "", text, flags=re.I | re.S)
    text = re.sub(r"\son\w+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", text, flags=re.I)
    with tempfile.TemporaryDirectory(prefix="aic-pdf-") as tmp:
        src = Path(tmp) / "in.html"
        src.write_text(text, encoding="utf-8")
        out = Path(tmp) / "out.pdf"
        cmd = [chrome, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--user-data-dir={tmp}/profile",
               "--host-resolver-rules=MAP * ~NOTFOUND", f"--print-to-pdf={out}", src.as_uri()]
        try:
            subprocess.run(cmd, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise ScheduleError(500, "Chrome tardó demasiado en hacer el PDF")
        if not out.is_file() or out.stat().st_size < 200:
            raise ScheduleError(500, "Chrome no pudo hacer el PDF")
        shutil.copyfile(out, pdf_path)


def clean(body):
    """Validates what the web sends; returns the fields a schedule keeps."""
    name = str(body.get("name") or "").strip()
    prompt = str(body.get("prompt") or "").strip()
    at = str(body.get("time") or "")
    if not 1 <= len(name) <= 60:
        raise ScheduleError(400, "ponle un nombre (hasta 60 caracteres)")
    if not 1 <= len(prompt) <= MAX_PROMPT:
        raise ScheduleError(400, f"escribe el prompt (hasta {MAX_PROMPT} caracteres)")
    if not TIME_RE.match(at):
        raise ScheduleError(400, "hora no válida (HH:MM)")
    days = body.get("days")
    if not isinstance(days, list) or not days or any(not isinstance(d, int) or isinstance(d, bool) or not 0 <= d <= 6 for d in days):
        raise ScheduleError(400, "elige al menos un día")
    project = str(body.get("project") or "")
    if project and not SLUG_RE.match(project):
        raise ScheduleError(400, "proyecto no válido")
    keep = body.get("keep", KEEP_DEFAULT)
    if not isinstance(keep, int) or isinstance(keep, bool) or not 0 <= keep <= 365:
        raise ScheduleError(400, "caducidad no válida (0 a 365 días)")
    artifact = body.get("artifact") or ""
    if artifact:
        try:
            artifacts_mod.check_slug(artifact)
        except artifacts_mod.ArtifactError as e:
            raise ScheduleError(400, e.message)
    return {"artifact": artifact, "keep": keep, "name": name, "prompt": prompt, "time": at, "days": sorted(set(days)), "project": project,
            "account": str(body.get("account") or "default"), "model": str(body.get("model") or ""),
            "pdf": bool(body.get("pdf", True)), "enabled": bool(body.get("enabled", True))}


class Schedules:
    def __init__(self, root, mgr, log=print, now=time.time, chrome=None, emit=None, artifacts=None, on_artifacts=None):
        self.root, self.mgr, self.log, self.now, self.chrome = Path(root), mgr, log, now, chrome
        self.artifacts, self.on_artifacts = artifacts, on_artifacts or (lambda: None)  # the store a run may republish into, and what tells the portal
        self.emit = emit or (lambda *a: None)
        self.path = self.root / "_local" / "programadas.json"
        self.lock = threading.Lock()
        self.running = {}   # schedule id -> {"cid", "date", "started"}
        self.stop = threading.Event()
        self.last_purge = 0

    # -- storage
    def _load(self):
        try:
            data = json.loads(self.path.read_text())
            return data["items"] if isinstance(data, dict) and isinstance(data.get("items"), list) else []
        except (OSError, ValueError, KeyError):
            return []

    def _save(self, items):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f".programadas.{secrets.token_hex(4)}.tmp")
        tmp.write_text(json.dumps({"items": items}, indent=1, ensure_ascii=False))
        os.replace(tmp, self.path)

    def _find(self, items, sid):
        if not ID_RE.match(str(sid or "")):
            raise ScheduleError(400, "id no válido")
        for it in items:
            if it["id"] == sid:
                return it
        raise ScheduleError(404, "esa programación no existe")

    # -- API (called from the editor routes)
    def clock(self):
        t = time.localtime(self.now())
        return {"epoch": self.now(), "iso": time.strftime("%Y-%m-%dT%H:%M:%S", t), "tz": time.strftime("%Z", t), "offset": time.strftime("%z", t)}

    def listing(self):
        with self.lock:
            items = [{**it, "running": it["id"] in self.running} for it in self._load()]
        return {"clock": self.clock(), "items": items, "pdf": bool(self.chrome or chrome_binary()), "days": DAYS}

    def save(self, body):
        fields = clean(body)
        if fields["artifact"]:
            self._check_target(fields["artifact"])
        with self.lock:
            items = self._load()
            sid = body.get("id")
            if sid:
                it = self._find(items, sid)
                it.update(fields)
            else:
                if len(items) >= MAX_ITEMS:
                    raise ScheduleError(409, "demasiadas programaciones; borra alguna")
                it = {"id": secrets.token_hex(5), **fields, "last": None}
                items.append(it)
            t = time.localtime(self.now())
            today = time.strftime("%Y-%m-%d", t)
            if t.tm_hour * 60 + t.tm_min >= int(it["time"][:2]) * 60 + int(it["time"][3:]) and (it.get("last") or {}).get("date") != today:
                it["last"] = {"date": today, "at": "", "status": "wait", "note": ""}  # its time already passed today: first run is the next day
            self._save(items)
        return it

    def _check_target(self, slug):
        """A schedule may only point at an artifact that exists, is published and was marked to be republished by itself."""
        try:
            r = self.artifacts.get(slug) if self.artifacts else None
        except artifacts_mod.ArtifactError as e:
            raise ScheduleError(404, e.message)
        if r is None:
            raise ScheduleError(409, "los artifacts no están disponibles en este equipo")
        if not r["auto"] or not r["published"]:
            raise ScheduleError(409, "ese artifact no está publicado o no está marcado para republicarse solo")

    def delete(self, sid):
        with self.lock:
            items = self._load()
            it = self._find(items, sid)
            self._save([x for x in items if x is not it])
            running = self.running.pop(sid, None)
        if running:
            self._close(running["cid"])
        return {"ok": True}

    def run_now(self, sid):
        with self.lock:
            it = self._find(self._load(), sid)
            if sid in self.running:
                raise ScheduleError(409, "ya se está ejecutando")
        self._start(it)
        return {"ok": True}

    def files(self, sid, date):
        """What a run left: every regular file in its folder (never links), with its size."""
        d = self._out(sid, date)
        out = []
        if d.is_dir():
            for p in sorted(d.iterdir()):
                if p.name != DONE and NAME_RE.match(p.name) and p.is_file() and not p.is_symlink():
                    out.append({"name": p.name, "size": p.stat().st_size, "type": mimetypes.guess_type(p.name)[0] or "application/octet-stream"})
        return {"files": out[:MAX_FILES]}

    def read(self, sid, date, name, offset):
        if not NAME_RE.match(str(name or "")):
            raise ScheduleError(400, "archivo no válido")
        p = self._out(sid, date) / name
        if p.is_symlink() or not p.is_file():
            raise ScheduleError(404, "ese archivo no existe")
        try:
            offset = max(0, int(offset))
        except (TypeError, ValueError):
            offset = 0
        total = p.stat().st_size
        with open(p, "rb") as f:
            f.seek(offset)
            data = f.read(CHUNK)
        return {"data": base64.b64encode(data).decode(), "offset": offset, "total": total, "done": offset + len(data) >= total}

    def _out(self, sid, date):
        if not ID_RE.match(str(sid or "")) or not DATE_RE.match(str(date or "")):
            raise ScheduleError(400, "datos no válidos")
        return self.root / "_propuestas" / "programadas" / sid / date

    # -- running
    def _prompt(self, it, date):
        out = f"{{optimia}}/_propuestas/programadas/{it['id']}/{date}"
        text = (f"Tarea programada «{it['name']}», lanzada automáticamente el {date}. No hay nadie delante: no hagas preguntas, decide tú y sigue. "
                f"Encargo: {it['prompt']}\n\n"
                f"Todo lo que entregues va como archivos en la carpeta {out}/ (ya existe; fuera de ella no se puede escribir). "
                "Puedes crear el formato que el encargo pida: documentos, hojas de cálculo, presentaciones, imágenes, datos, código… Si te falta una herramienta, "
                "usa Bash y lo que haya en el equipo o lo que puedas instalar en tu carpeta temporal. Nombres de archivo simples, sin barras.\n")
        if it.get("pdf"):
            text += f"Entrega además {out}/{REPORT}: un único HTML autocontenido (CSS dentro, sin scripts ni recursos externos, pensado para A4 con @page y márgenes, fuentes del sistema); se convertirá solo en PDF.\n"
        if it.get("artifact"):
            text += (f"Entrega además una página web en la carpeta {out}/{PAGE}/ (con su index.html) que sustituirá a la que ya está publicada en el artifact «{it['artifact']}»: "
                     "sigue las reglas de {optimia}/asistentes/artifact.md (estática, rutas relativas, nada externo) y no incluyas datos privados, porque puede ser pública. "
                     "Si no puedes hacerla bien, no crees la carpeta: así se conserva la versión publicada.\n")
        text += f"Cuando todos los archivos estén escritos, crea el último {out}/{DONE} (vacío) y termina con la palabra «Hecho»."
        return text

    def _start(self, it):
        date = time.strftime("%Y-%m-%d", time.localtime(self.now()))
        out = self._out(it["id"], date)
        out.mkdir(parents=True, exist_ok=True)
        for old in (REPORT, PDF):
            (out / old).unlink(missing_ok=True)
        if (out / PAGE).is_symlink():
            (out / PAGE).unlink()
        else:
            shutil.rmtree(out / PAGE, ignore_errors=True)  # a page left by an earlier run today must not be republished as this run's
        try:
            cid = self.mgr.create(it["project"], "claude", f"⏰ {it['name']}", it["account"], it["model"], 120, 32, "", "", prompt=self._prompt(it, date), unattended=True)
        except Exception as e:  # a console error must not stop the scheduler
            self._finish(it["id"], date, "error", f"no se pudo abrir la consola: {getattr(e, 'message', e)}")
            return
        with self.lock:
            self.running[it["id"]] = {"cid": cid, "date": date, "started": self.now()}
        self.log(f"schedule {it['name']}: started ({cid})")
        self.emit("tasks", it["name"], "Tarea en marcha", f"/?open=cons:{cid}", f"task-{it['id']}")

    def _finish(self, sid, date, status, note=""):
        name = None
        with self.lock:
            items = self._load()
            for it in items:
                if it["id"] == sid:
                    it["last"] = {"date": date, "at": time.strftime("%H:%M", time.localtime(self.now())), "status": status, "note": note}
                    self._save(items)
                    name = it["name"]
                    break
        said = {"ok": f"Tarea lista: {note}" if note else "Tarea lista: ya puedes ver los archivos", "error": f"Tarea fallida: {note}", "skipped": f"Tarea saltada: {note}"}.get(status)
        if name and said:
            self.emit("tasks", name, said, "/?open=sched", f"task-{sid}")

    def _close(self, cid):
        try:
            self.mgr.close(cid)
        except Exception:
            pass

    def _poll(self):
        for sid, run in list(self.running.items()):
            out = self._out(sid, run["date"])
            files = [p for p in out.rglob("*") if p.is_file() and not p.is_symlink()] if out.is_dir() else []
            newest = max((p.stat().st_mtime for p in files), default=0)
            marker = (out / DONE).is_file()
            age = self.now() - run["started"]
            finished = bool(files) and ((marker and time.time() - newest >= 3) or time.time() - newest >= QUIET)
            if finished:
                with self.lock:
                    it = next((x for x in self._load() if x["id"] == sid), None)
                    self.running.pop(sid, None)
                status, note = "ok", ""
                report = out / REPORT
                if it and it.get("pdf") and report.is_file() and not report.is_symlink():
                    try:
                        make_pdf(report, out / PDF, self.chrome)
                    except ScheduleError as e:
                        status, note = "error", e.message
                elif it and it.get("pdf"):
                    status, note = "error", "no entregó el informe.html para el PDF"
                if status == "ok" and it and it.get("artifact"):
                    status, note = self._republish(it, out)
                self._finish(sid, run["date"], status, note)
                self._close(run["cid"])
                self.log(f"schedule {sid}: {status} {note}")
            elif age > LIMIT:
                with self.lock:
                    self.running.pop(sid, None)
                self._finish(sid, run["date"], "error", "no entregó nada a tiempo")
                self._close(run["cid"])

    def _republish(self, it, out):
        """Puts the page a run delivered in the artifact it points at. Returns (status, note); a refusal leaves the
        published version exactly as it was."""
        page = out / PAGE
        if not page.is_dir() or page.is_symlink():
            return "error", f"no entregó la carpeta {PAGE}/: el artifact «{it['artifact']}» sigue como estaba"
        try:
            n = self.artifacts.republish(it["artifact"], page, source=f"programada {it['id']}")
        except artifacts_mod.ArtifactError as e:
            return "error", f"no se republicó «{it['artifact']}» ({e.message}): sigue la versión anterior"
        try:
            self.on_artifacts()
        except Exception as e:  # the copy reaches the portal later anyway (on connect)
            self.log(f"artifacts: could not tell the portal: {e!r}")
        public = " (es público)" if self.artifacts.get(it["artifact"])["visibility"] == "publico" else ""
        return "ok", f"republicado «{it['artifact']}», versión {n}{public}"

    def _due(self):
        t = time.localtime(self.now())
        today, minute = time.strftime("%Y-%m-%d", t), t.tm_hour * 60 + t.tm_min
        for it in self._load():
            if not it.get("enabled") or it["id"] in self.running or t.tm_wday not in it["days"]:
                continue
            if (it.get("last") or {}).get("date") == today:
                continue
            h, m = map(int, it["time"].split(":"))
            late = (minute - (h * 60 + m)) * 60
            if 0 <= late <= GRACE:
                yield it
            elif late > GRACE:
                self._finish(it["id"], today, "skipped", "el equipo estaba apagado a su hora")

    def purge(self):
        """Deletes the run folders older than their schedule's `keep` days (7 for a schedule that no longer exists)."""
        base = self.root / "_propuestas" / "programadas"
        if not base.is_dir():
            return
        keep_by_id = {it["id"]: it.get("keep", KEEP_DEFAULT) for it in self._load()}
        today = time.strftime("%Y-%m-%d", time.localtime(self.now()))
        now_day = time.mktime(time.strptime(today, "%Y-%m-%d"))
        for sdir in base.iterdir():
            if sdir.is_symlink() or not sdir.is_dir() or not ID_RE.match(sdir.name):
                continue
            keep = keep_by_id.get(sdir.name, KEEP_DEFAULT)
            running_date = (self.running.get(sdir.name) or {}).get("date")
            for ddir in sdir.iterdir():
                if ddir.is_symlink() or not ddir.is_dir() or not DATE_RE.match(ddir.name) or ddir.name == running_date:
                    continue
                try:
                    age = round((now_day - time.mktime(time.strptime(ddir.name, "%Y-%m-%d"))) / 86400)
                except ValueError:
                    continue
                if keep and age >= keep:
                    shutil.rmtree(ddir, ignore_errors=True)
                    self.log(f"schedule {sdir.name}: removed {ddir.name} ({age} days old)")
            if not any(sdir.iterdir()):
                sdir.rmdir()

    def tick(self):
        if time.time() - self.last_purge >= PURGE_EVERY:
            self.last_purge = time.time()
            self.purge()
        self._poll()
        for it in list(self._due()):
            self._start(it)

    def start(self):
        def loop():
            while not self.stop.wait(15):
                try:
                    self.tick()
                except Exception as e:
                    self.log(f"schedules: {e!r}")
        threading.Thread(target=loop, daemon=True, name="schedules").start()
