import base64
import os
import tempfile
import time
import unittest
from pathlib import Path

import schedules

BODY = {"name": "Noticias", "prompt": "Resume las noticias importantes.", "time": "07:00", "days": [0, 1, 2, 3, 4], "pdf": False}


class FakeConsoles:
    def __init__(self):
        self.created, self.closed = [], []

    def create(self, project, engine, title, account, model, cols, rows, guide, topic, prompt="", unattended=False):
        self.created.append({"title": title, "prompt": prompt, "unattended": unattended, "project": project})
        return "c" + str(len(self.created))

    def close(self, cid):
        self.closed.append(cid)


def at(day, hhmm):
    """Epoch of a local time on a given day (2026-12-07 is a Monday)."""
    return time.mktime(time.strptime(f"{day} {hhmm}", "%Y-%m-%d %H:%M"))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.mgr = FakeConsoles()
        self.clock = [at("2026-12-07", "06:00")]
        self.s = schedules.Schedules(self.root, self.mgr, log=lambda m: None, now=lambda: self.clock[0])
        self.addCleanup(self.tmp.cleanup)


class Validation(Base):
    def test_rejects_bad_input(self):
        for patch in ({"name": ""}, {"prompt": ""}, {"prompt": "x" * 5000}, {"time": "7:00"}, {"time": "25:00"}, {"days": []}, {"days": [7]}, {"days": ["1"]}, {"days": [True]}, {"project": "../x"}):
            with self.assertRaises(schedules.ScheduleError, msg=str(patch)):
                self.s.save({**BODY, **patch})

    def test_saves_and_lists_with_the_clock(self):
        it = self.s.save(BODY)
        r = self.s.listing()
        self.assertEqual([x["id"] for x in r["items"]], [it["id"]])
        self.assertEqual(r["clock"]["iso"], "2026-12-07T06:00:00")

    def test_a_time_already_passed_today_starts_tomorrow(self):
        self.clock[0] = at("2026-12-07", "09:00")
        self.s.save(BODY)
        self.s.tick()
        self.assertEqual(self.mgr.created, [])
        self.clock[0] = at("2026-12-08", "07:00")
        self.s.tick()
        self.assertEqual(len(self.mgr.created), 1)


class Notices(Base):
    def test_start_and_end_of_a_run_are_announced(self):
        sent = []
        self.s.emit = lambda *a: sent.append(a)
        it = self.s.save({**BODY, "pdf": False})
        self.clock[0] = at("2026-12-07", "07:00")
        self.s.tick()
        out = self.root / "_propuestas" / "programadas" / it["id"] / "2026-12-07"
        (out / "a.txt").write_text("x")
        (out / "listo.txt").write_text("")
        for f in out.iterdir():
            os.utime(f, (time.time() - 60,) * 2)
        self.s.tick()
        self.assertEqual([(a[0], a[1], a[2]) for a in sent], [("tasks", "Noticias", "Tarea en marcha"), ("tasks", "Noticias", "Tarea lista: ya puedes ver los archivos")])
        self.assertEqual(sent[1][3], "/?open=sched")


class Running(Base):
    def test_runs_once_at_its_time_on_its_days(self):
        self.s.save(BODY)
        self.s.tick()
        self.assertEqual(self.mgr.created, [])           # 06:00: too early
        self.clock[0] = at("2026-12-07", "07:00")
        self.s.tick()
        self.s.tick()
        self.assertEqual(len(self.mgr.created), 1)        # not twice
        run = self.mgr.created[0]
        self.assertTrue(run["unattended"])
        self.assertIn("Resume las noticias", run["prompt"])
        self.assertIn("{optimia}/_propuestas/programadas/", run["prompt"])

    def test_weekend_is_skipped(self):
        self.s.save(BODY)
        self.clock[0] = at("2026-12-12", "07:05")  # Saturday
        self.s.tick()
        self.assertEqual(self.mgr.created, [])

    def test_a_run_missed_by_hours_is_skipped_not_run_late(self):
        self.s.save(BODY)
        self.clock[0] = at("2026-12-07", "12:00")
        self.s.tick()
        self.assertEqual(self.mgr.created, [])
        self.assertEqual(self.s.listing()["items"][0]["last"]["status"], "skipped")

    def test_report_is_collected_and_the_console_closed(self):
        it = self.s.save(BODY)
        self.clock[0] = at("2026-12-07", "07:00")
        self.s.tick()
        out = self.root / "_propuestas" / "programadas" / it["id"] / "2026-12-07"
        (out / "informe.html").write_text("<h1>hola</h1>")
        (out / "datos.csv").write_text("a,b\n")
        (out / "listo.txt").write_text("")
        old = time.time() - 60
        for f in out.iterdir():
            os.utime(f, (old, old))
        self.s.tick()
        self.assertEqual(sorted(f["name"] for f in self.s.files(it["id"], "2026-12-07")["files"]), ["datos.csv", "informe.html"])
        last = self.s.listing()["items"][0]["last"]
        self.assertEqual(last["status"], "ok")
        self.assertEqual(self.mgr.closed, ["c1"])
        self.assertFalse(self.s.listing()["items"][0]["running"])

    def test_a_run_with_files_but_no_marker_ends_when_they_stop_changing(self):
        it = self.s.save({**BODY, "pdf": False})
        self.clock[0] = at("2026-12-07", "07:00")
        self.s.tick()
        out = self.root / "_propuestas" / "programadas" / it["id"] / "2026-12-07"
        (out / "foto.png").write_bytes(b"\x89PNG")
        self.s.tick()
        self.assertTrue(self.s.listing()["items"][0]["running"])  # just written: still working
        old = time.time() - schedules.QUIET - 5
        os.utime(out / "foto.png", (old, old))
        self.s.tick()
        self.assertEqual(self.s.listing()["items"][0]["last"]["status"], "ok")

    def test_a_pdf_run_without_html_is_an_error(self):
        it = self.s.save(BODY | {"pdf": True})
        self.clock[0] = at("2026-12-07", "07:00")
        self.s.tick()
        out = self.root / "_propuestas" / "programadas" / it["id"] / "2026-12-07"
        (out / "x.txt").write_text("x")
        (out / "listo.txt").write_text("")
        for f in out.iterdir():
            os.utime(f, (time.time() - 60,) * 2)
        self.s.tick()
        self.assertEqual(self.s.listing()["items"][0]["last"]["status"], "error")

    def test_a_run_without_report_gives_up(self):
        self.s.save(BODY)
        self.clock[0] = at("2026-12-07", "07:00")
        self.s.tick()
        self.clock[0] += schedules.LIMIT + 1
        self.s.tick()
        self.assertEqual(self.s.listing()["items"][0]["last"]["status"], "error")
        self.assertEqual(self.mgr.closed, ["c1"])

    def test_run_now_and_delete(self):
        it = self.s.save(BODY)
        self.s.run_now(it["id"])
        with self.assertRaises(schedules.ScheduleError):
            self.s.run_now(it["id"])
        self.s.delete(it["id"])
        self.assertEqual(self.s.listing()["items"], [])
        self.assertEqual(self.mgr.closed, ["c1"])


class Retention(Base):
    def make_run(self, sid, date):
        d = self.root / "_propuestas" / "programadas" / sid / date
        d.mkdir(parents=True)
        (d / "informe.html").write_text("x")
        return d

    def test_old_runs_are_removed_after_their_keep_days(self):
        it = self.s.save({**BODY, "keep": 7})
        self.clock[0] = at("2026-12-20", "12:00")
        old, edge, fresh = (self.make_run(it["id"], d) for d in ("2026-12-10", "2026-12-13", "2026-12-14"))
        self.s.purge()
        self.assertFalse(old.exists())
        self.assertFalse(edge.exists())      # 7 days old: gone
        self.assertTrue(fresh.exists())      # 6 days old: kept

    def test_zero_keeps_forever_and_orphans_use_the_default(self):
        it = self.s.save({**BODY, "keep": 0})
        self.clock[0] = at("2026-12-20", "12:00")
        kept = self.make_run(it["id"], "2026-01-01")
        orphan = self.make_run("abcdef0123", "2026-12-01")
        self.s.purge()
        self.assertTrue(kept.exists())
        self.assertFalse(orphan.exists())
        self.assertFalse(orphan.parent.exists())

    def test_keep_is_validated_and_defaults_to_seven(self):
        self.assertEqual(self.s.save(BODY)["keep"], 7)
        for bad in (-1, 400, "7", True):
            with self.assertRaises(schedules.ScheduleError):
                self.s.save({**BODY, "keep": bad})


class Files(Base):
    def test_reads_in_chunks_and_refuses_odd_names(self):
        it = self.s.save(BODY)
        d = self.root / "_propuestas" / "programadas" / it["id"] / "2026-12-07"
        d.mkdir(parents=True)
        (d / "informe.pdf").write_bytes(b"%PDF" + b"x" * (schedules.CHUNK + 10))
        a = self.s.read(it["id"], "2026-12-07", "informe.pdf", 0)
        self.assertFalse(a["done"])
        b = self.s.read(it["id"], "2026-12-07", "informe.pdf", len(base64.b64decode(a["data"])))
        self.assertTrue(b["done"])
        for args in ((it["id"], "2026-12-07", "../x", 0), (it["id"], "2026-12-07", ".hidden", 0), (it["id"], "../..", "informe.pdf", 0), ("../etc", "2026-12-07", "informe.pdf", 0)):
            with self.assertRaises(schedules.ScheduleError):
                self.s.read(*args)

    def test_a_symlinked_report_is_not_served(self):
        it = self.s.save(BODY)
        d = self.root / "_propuestas" / "programadas" / it["id"] / "2026-12-07"
        d.mkdir(parents=True)
        (d / "informe.pdf").symlink_to("/etc/passwd")
        with self.assertRaises(schedules.ScheduleError):
            self.s.read(it["id"], "2026-12-07", "informe.pdf", 0)


@unittest.skipUnless(schedules.chrome_binary(), "needs Chrome or Chromium")
class Pdf(Base):
    def test_html_becomes_a_pdf_without_running_scripts(self):
        src = self.root / "in.html"
        src.write_text("<!doctype html><meta charset=utf-8><h1>Noticias áéñ</h1><script>document.body.innerHTML='PWNED'</script><img src='http://example.com/x.png'>")
        schedules.make_pdf(src, self.root / "out.pdf")
        self.assertTrue((self.root / "out.pdf").read_bytes().startswith(b"%PDF"))


class Republishing(Base):
    def setUp(self):
        super().setUp()
        import artifacts as art
        (self.root / "_local").mkdir(exist_ok=True)
        self.store = art.Artifacts(self.root)
        self.told = []
        self.s = schedules.Schedules(self.root, self.mgr, log=lambda m: None, now=lambda: self.clock[0], artifacts=self.store, on_artifacts=lambda: self.told.append(1))
        src = self.root / "src"
        src.mkdir()
        (src / "index.html").write_text("<h1>v1</h1>")
        self.src = src
        self.store.create("diario", "Diario", "publico", auto=True)
        self.store.add_version("diario", src, publish=True)
        self.sent = []
        self.s.emit = lambda *a: self.sent.append(a)

    def run_once(self, page=None):
        it = self.s.save({**BODY, "artifact": "diario"})
        self.clock[0] = at("2026-12-07", "07:00")
        self.s.tick()
        out = self.root / "_propuestas" / "programadas" / it["id"] / "2026-12-07"
        (out / "a.txt").write_text("x")
        if page:
            (out / "artifact").mkdir()
            for name, text in page.items():
                (out / "artifact" / name).write_text(text)
        (out / "listo.txt").write_text("")
        for f in out.rglob("*"):
            os.utime(f, (time.time() - 60,) * 2)
        self.s.tick()
        return self.s.listing()["items"][0]["last"]

    def test_a_run_replaces_the_published_page_and_tells_the_portal(self):
        last = self.run_once({"index.html": "<h1>v2</h1>"})
        self.assertEqual(last["status"], "ok")
        self.assertIn("versión 2", last["note"])
        self.assertIn("es público", last["note"])
        r = self.store.get("diario")
        self.assertEqual((r["published"], len(r["versions"])), (2, 2))
        self.assertEqual(self.told, [1])
        self.assertIn("republicado", self.sent[-1][2])

    def test_the_task_asks_for_the_page_in_its_own_folder(self):
        self.s.save({**BODY, "artifact": "diario"})
        self.clock[0] = at("2026-12-07", "07:00")
        self.s.tick()
        self.assertIn("/artifact/", self.mgr.created[0]["prompt"])
        self.assertIn("asistentes/artifact.md", self.mgr.created[0]["prompt"])

    def test_a_refused_page_keeps_the_published_version(self):
        last = self.run_once({"index.html": "<h1>v2</h1>", "run.sh": "rm -rf /"})  # a type that is not allowed
        self.assertEqual(last["status"], "error")
        self.assertIn("sigue la versión anterior", last["note"])
        r = self.store.get("diario")
        self.assertEqual((r["published"], len(r["versions"])), (1, 1))
        self.assertEqual(self.told, [])

    def test_no_page_means_nothing_changes(self):
        last = self.run_once()
        self.assertEqual(last["status"], "error")
        self.assertEqual(self.store.get("diario")["published"], 1)

    def test_only_an_artifact_marked_auto_and_published_can_be_a_target(self):
        self.store.create("manual", "M", "login", auto=False)
        self.store.add_version("manual", self.src, publish=True)
        self.store.create("borrador", "B", "login", auto=True)
        for slug in ("manual", "borrador", "no-existe"):
            with self.assertRaises(schedules.ScheduleError, msg=slug):
                self.s.save({**BODY, "artifact": slug})
        with self.assertRaises(schedules.ScheduleError):
            self.s.save({**BODY, "artifact": "../x"})

    def test_unmarking_the_artifact_stops_the_republishing(self):
        self.s.save({**BODY, "artifact": "diario"})
        self.store.set("diario", auto=False)
        self.clock[0] = at("2026-12-07", "07:00")
        self.s.tick()
        it = self.s.listing()["items"][0]
        out = self.root / "_propuestas" / "programadas" / it["id"] / "2026-12-07"
        (out / "artifact").mkdir()
        (out / "artifact" / "index.html").write_text("<h1>v2</h1>")
        (out / "listo.txt").write_text("")
        for f in out.rglob("*"):
            os.utime(f, (time.time() - 60,) * 2)
        self.s.tick()
        self.assertEqual(self.store.get("diario")["published"], 1)
        self.assertEqual(self.s.listing()["items"][0]["last"]["status"], "error")

    def test_a_previous_version_can_be_published_again(self):
        self.run_once({"index.html": "<h1>v2</h1>"})
        self.store.publish("diario", 1)
        self.assertEqual(self.store.get("diario")["published"], 1)


if __name__ == "__main__":
    unittest.main()
