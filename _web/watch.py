"""Tells the owner when a console stops to ask something. Runs where the consoles run (see Consoles.list)."""
import threading


class Attention:
    def __init__(self, mgr, emit, log=print, interval=8):
        self.mgr, self.emit, self.log, self.interval = mgr, emit, log, interval
        self.waiting = None  # console id -> was it waiting at the last look; None until the first look
        self.stop = threading.Event()

    def tick(self):
        now = {c["id"]: (bool(c.get("waiting")), c.get("title") or "Consola") for c in self.mgr.list()}
        if self.waiting is not None:  # the first look only records: what was already waiting is not news
            for cid, (wait, title) in now.items():
                if wait and not self.waiting.get(cid, False):
                    self.emit("attention", title, "Necesita tu atención", f"/?open=cons:{cid}", f"cons-{cid}")
        self.waiting = {cid: w for cid, (w, _) in now.items()}

    def start(self):
        def loop():
            while not self.stop.wait(self.interval):
                try:
                    self.tick()
                except Exception as e:  # tmux hiccups must not end the watcher
                    self.log(f"attention: {e!r}")
        threading.Thread(target=loop, daemon=True, name="attention").start()
