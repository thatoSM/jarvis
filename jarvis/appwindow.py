"""The Jarvis app: one window ("open Jarvis" or the tray). It runs as its own program, so closing it leaves Jarvis running.
pywebview + WebView2; the page is handed over as text, so no network port is opened and it works offline."""
import base64
import io
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from .browser import why
from . import result as res
from . import appdata, camera, checkpoint, config, confirm, features, hud, identity, localcmd, memory, news, packs, persona, phone, plugins, privacy, rules, trace
from . import hudpanels
from .winproc import NO_WINDOW

PAGE = Path(__file__).resolve().parent / "app"
HOLOLAB = "https://hololab-earth-watch.tsmofokeng1118.workers.dev"  # the globe panel opens it
QUESTION_WAIT = 60.0  # no click on yes/no for this long counts as no
SWITCHES = [name for name in features.FEATURES]


def page() -> str:
    """The whole app as one piece of text: nothing is fetched, so it works offline and needs no port."""
    read = lambda name: (PAGE / name).read_text(encoding="utf-8")  # noqa: E731
    css = read("hud.css").replace("/*FONTS*/", _fonts(), 1)
    code = read("motion.js") + read("core.js") + read("core3d.js") + read("hud.js")
    html = identity.show(read("index.html").replace("/*HUDCSS*/", css, 1).replace("/*HUD*/", code, 1))
    # HUD_CORE=old in .env keeps the flat core instead of the 3D one
    old = 'window.HUD_CORE="old";' if os.getenv("HUD_CORE", "").strip().lower() == "old" else ""
    return html.replace("/*THREE*/", old + read("three.min.js"), 1)


def _fonts() -> str:
    """The two free fonts (SIL Open Font License, app/fonts/OFL.txt), put into the page so nothing is fetched."""
    face = "@font-face{{font-family:'{}';font-weight:{};src:url(data:font/woff2;base64,{}) format('woff2')}}"
    return "".join(face.format(name, weight, base64.b64encode((PAGE / "fonts" / file).read_bytes()).decode())
                   for name, weight, file in (("Exo 2", "100 900", "exo2.woff2"), ("Rajdhani", "600", "rajdhani.woff2")))


class Api:
    """What the page can call. It asks the same Jarvis code as the voice does, with the same yes/no checks."""

    def __init__(self, brain_factory=None):
        self._factory, self._brain = brain_factory, None
        self._job = {"state": "idle", "answer": "", "question": "", "proof": []}
        self._reply = threading.Event()
        self._test, self.on_change, self.first = None, None, ""
        self._adding = {"running": False, "line": ""}
        self._yes = False
        self._installing = ""
        self._lock = threading.Lock()
        confirm.set_confirmer(self._confirm)

    def _confirm(self, question):
        self._reply.clear()
        self._yes = False
        self._job.update(state="asking", question=question)
        self._reply.wait(QUESTION_WAIT)
        self._job.update(state="working", question="")
        return self._yes

    def confirm(self, yes):
        self._yes = bool(yes)
        self._reply.set()

    def ask(self, text):
        text = identity.heard((text or "").strip())
        with self._lock:
            if not text or self._job["state"] != "idle" and self._job["state"] != "done":
                return False
            self._job = {"state": "working", "answer": "", "question": "", "proof": []}
        appdata.use("history")
        if re.search(appdata.PC_WORDS, text, re.I):
            appdata.use("pc")
        threading.Thread(target=self._work, args=(text,), daemon=True, name="app-ask").start()
        return True

    def _work(self, text):
        hud.heard(text)
        hud.answer("")
        try:
            confirm.begin_turn(text)
            local = localcmd.try_local(text)
            if local is not None:
                answer = checkpoint.local(local)
            else:
                if self._brain is None:
                    self._brain = self._factory() if self._factory else _brain()
                answer = self._brain.ask(text)
            answer = answer if (answer or "").strip() else checkpoint.NO_ANSWER
            entry = trace.write(None if local is not None else confirm.current(), text, answer, "app") or {}
            if entry.get("ending") == "failed":
                appdata.use("logs")
        except Exception as err:
            appdata.use("logs")
            answer, entry = f"That failed: {str(err)[:200]}", {}
        finally:
            confirm.end_turn()
        hud.answer(answer)
        self._job = {"state": "done", "answer": answer, "question": "", "proof": entry.get("tools", [])}

    def poll(self):
        return dict(self._job)

    def boot(self):
        appdata.use("storage")  # always offered: you should not have to use it to find what takes the space
        return {"parts": appdata.visible(), "all": appdata.state()["all"], "open": self.first}

    # ---------- Settings > Assistant ----------
    def assistant(self):
        return persona.info()

    def check_name(self, name):
        return persona.check(name)

    def hear_name(self, name, voice=""):
        return persona.say(name, voice)

    def test_name(self, name):
        wanted = persona.check(name)["name"]
        if not wanted or (self._test is not None and self._test.state["running"]):
            return False
        self._test = persona.NameTest(wanted).start()
        return True

    def test_state(self):
        return dict(self._test.state) if self._test is not None else {}

    def save_name(self, name):
        wanted = persona.check(name)["name"]
        aliases = self._test.state["aliases"] if self._test is not None and self._test.name == wanted else []
        return self._changed(persona.save_name(name, aliases))

    def save_voice(self, voice):
        return self._changed(persona.choose_voice(voice))

    def reset_assistant(self):
        identity.reset()
        return self._changed("")

    def _changed(self, problem):
        """The running assistant sees the file and restarts itself; this window just takes the new name."""
        if not problem and self.on_change:
            self.on_change()
        return {"problem": problem, **persona.info()}

    # ---------- Storage ----------
    def storage(self):
        return {**packs.storage(), "adding": dict(self._adding)}

    def remove_part(self, key):
        problem = packs.remove(key)
        return {**self.storage(), "problem": problem}

    def add_offline(self):
        """The Offline pack downloads in its own program; the page asks storage() how far it is."""
        with self._lock:
            if self._adding["running"]:
                return False
            self._adding = {"running": True, "line": "Starting..."}
        threading.Thread(target=self._add, daemon=True, name="app-offline-pack").start()
        return True

    def _add(self):
        line = "Could not start the download."
        try:
            with subprocess.Popen([packs._python(), "-m", "jarvis.packs", "install"], cwd=config.ROOT, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW) as job:
                for text in job.stdout:  # text mode also splits the progress bars' carriage returns
                    if text.strip():
                        line = text.strip()[-200:]
                        self._adding["line"] = line
        except OSError as err:
            line = f"That failed: {err}"
        self._adding = {"running": False, "line": line}

    # ---------- the HUD ----------
    def open_news(self, url):
        """A headline was clicked: only a link that is in the news list is opened, in your own browser."""
        if any(row["url"] == url for row in news.latest()) and url.startswith(("http://", "https://")):
            webbrowser.open(url)

    def open_hololab(self):
        """The globe panel was clicked: your Earth Watch page, in your own browser."""
        webbrowser.open(HOLOLAB)

    def hud(self):
        """Read about eight times a second while the HUD shows: two small files and nothing slow."""
        feed = hud.read()
        if self._job["state"] in ("working", "asking"):  # typed here: this window knows its own state best
            feed["state"] = "waiting" if self._job["state"] == "asking" else "acting" if feed["state"] == "acting" else "thinking"
        cam = camera.status()
        cam["watching"] = camera.live_state()
        if cam["on"] and (jpeg := camera.picture()):
            cam["picture"] = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
        return {**feed, **hudpanels.extras(), **hudpanels.surroundings(feed), "name": identity.name(), "camera": {**cam, "installing": self._installing}, "earth": bool(appdata.state()["earth"])}

    def levels(self):
        """What he is doing, how loud you and he are, and what just happened: read 25 times a second."""
        found = hudpanels.levels()
        if self._job["state"] in ("working", "asking"):  # typed here: this window knows its own state best
            found["state"] = "waiting" if self._job["state"] == "asking" else "acting" if found.get("state") == "acting" else "thinking"
        return found

    def earth_maps(self):
        """The four 2K Earth pictures, asked for the first time the globe shows: inside the page they would make it too big
        for the window to load (WebView2 takes about 2 MB of text)."""
        kinds = {"day": "webp", "night": "webp", "brc": "jpg", "wat": "webp"}
        return {name: f"data:image/{'jpeg' if kind == 'jpg' else kind};base64," +
                base64.b64encode((PAGE / "earth" / f"{name}_2k.{kind}").read_bytes()).decode() for name, kind in kinds.items()}

    def core_fallback(self, why):
        """The page went back to the flat core: one line in the log, so you can see why."""
        try:
            (config.ROOT / "logs").mkdir(exist_ok=True)
            with open(config.ROOT / "logs" / "app.log", "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} 3D core off, old core on: {str(why)[:200]}\n")
        except OSError:
            pass  # a log that cannot be written must never stop the app

    def screen(self):
        """A small picture of your screen, only while he is acting. It goes from this PC to this window and is not kept."""
        from . import sight
        if sight.picture_block(sight.foreground_title()):
            return ""
        try:
            from PIL import ImageGrab
            image = ImageGrab.grab()
            image.thumbnail((400, 400))
            out = io.BytesIO()
            image.convert("RGB").save(out, "JPEG", quality=60)
        except Exception:
            return ""
        return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()

    def set_earth(self, on):
        appdata.set_earth(bool(on))
        return bool(on)

    def camera(self, on):
        """The Camera button. The first time, it downloads the parts; the page has asked you before calling this."""
        if not on:
            features.set_on("camera", False)
            camera.shutdown()
            return ""
        if not camera.installed():
            with self._lock:
                if self._installing:
                    return self._installing
                self._installing = "Starting the download..."
            threading.Thread(target=self._install_camera, daemon=True, name="app-camera").start()
            return self._installing
        if app := camera.holder():
            return f"Close {app}, it is holding the webcam."
        features.set_on("camera", True)
        return "" if camera.start() else "I could not start the camera."

    def _install_camera(self):
        problem = camera.install(lambda line: setattr(self, "_installing", line))
        self._installing = ""
        if not problem:
            self.camera(True)
        else:
            hud.answer(problem)

    def delete_store(self, key):
        said = privacy.delete(str(key))
        return {"said": said, "stores": privacy.listing()}

    def open_page(self, name):
        appdata.use(name)
        data = {"pc": appdata.pc_info, "history": appdata.history, "logs": appdata.logs, "memory": appdata.facts,
                "settings": self.settings, "help": lambda: [], "rules": self.rules, "why": why.recent,
                "fans": lambda: [], "privacy": privacy.listing,
                "plugins": plugins.listing,
                "storage": self.storage,
                "phone": lambda: phone.info() if features.on("phone") else [["Phone", "switched off: turn it on in Settings"]]}.get(name)
        return {"name": name, "data": data() if data else [], "parts": appdata.visible()}

    def settings(self):
        switches = [[n, features.FEATURES[n][0], features.on(n)] for n in SWITCHES]
        switches.append(["calm", "Calm motion", appdata.state()["calm"]])
        return {"all": appdata.state()["all"], "switches": switches}

    def rules(self, problem=""):
        return {"on": features.on("rules"), "problem": problem, "rules": [{k: r[k] for k in ("name", "app", "trigger", "do")} for r in rules.load()]}

    def save_rule(self, old, rule):
        """An edit or a new rule from the page: the same checks as by voice."""
        try:
            name, app, trigger, steps = str(rule["name"]).strip(), str(rule["app"]).strip(), dict(rule["trigger"]), [dict(s) for s in rule["do"]]
            if not features.on("rules"):
                return self.rules("Fast rules are switched off: turn them on in Settings")
            why = rules.update(old, name, app, trigger, steps) if old else rules.add(trigger, steps, app, name)
        except (KeyError, TypeError, ValueError):
            why = "that rule is not complete"
        return self.rules(why)

    def delete_rule(self, name):
        rules.remove(str(name))
        return self.rules()

    def set_switch(self, name, on):
        if name == "all":
            appdata.show_all(on)
        elif name == "calm":
            appdata.set_calm(bool(on))
        elif name in features.FEATURES:
            features.set_on(name, bool(on))
        return self.settings()

    def live(self):
        reading = appdata.live()
        reading["net"] = appdata.network(time.time())
        appdata.sample(time.time(), reading)
        return reading

    def timeline(self):
        now = time.time()
        events = []
        for e in appdata.history(100):
            try:
                at = time.mktime(time.strptime(e["time"], "%Y-%m-%d %H:%M:%S"))
            except (KeyError, ValueError):
                continue
            events.append([at, e.get("heard", ""), e.get("ending") == "failed"])
        return {"now": now, "samples": appdata.samples(now), "events": events}

    def forget(self, key):
        """Your own click on Forget is the yes: the page asks "sure?" first."""
        with memory.db():
            memory.db().execute("DELETE FROM facts WHERE key = ?", (str(key),))
        return appdata.facts()

    def last_problem(self):
        return appdata.last_problem()

    def delete_history(self):
        return appdata.delete_history()


def _data_url(path):
    try:
        return "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode()
    except OSError:
        return ""


def _brain():
    from .brain import Brain
    return Brain()


def launch(open_on: str = "") -> bool:
    """Start the app as its own program. False when it could not start."""
    if config.UNDER_TEST:
        return False
    python = Path(sys.executable)
    quiet = python.with_name("pythonw.exe")
    try:
        subprocess.Popen([str(quiet if quiet.exists() else python), "-m", "jarvis.appwindow", *([open_on] if open_on else [])], cwd=str(config.ROOT), creationflags=NO_WINDOW)
        return True
    except OSError:
        return False


def is_mine(spoken) -> bool:
    """"Jarvis", "the Jarvis app" (or your own name for him): this app, not a program in the Start menu."""
    words = [w for w in "".join(c if c.isalnum() else " " for c in (spoken or "").lower()).split() if w not in ("the", "app", "application")]
    return " ".join(words) in ("jarvis", identity.name().lower())


def bring_up():
    """The app in front, started when it is not open."""
    from . import winfocus
    title = identity.name()
    said = "Opening Jarvis."
    if winfocus.focus(lambda t: t == title):  # the exact title: a console window that mentions him is not the app
        return res.ok(said, "its window is in front", say=said)
    if launch():
        return res.ok(said, "started the app", say=said)
    return res.failed("I could not start the app.", "it did not start", "the app program")


def _only_one():
    """A named mutex: a second "open Jarvis" does not open a second window."""
    if sys.platform != "win32":
        return True
    import ctypes
    _only_one.handle = ctypes.windll.kernel32.CreateMutexW(None, False, "JarvisAppWindow")
    if ctypes.windll.kernel32.GetLastError() != 183:  # ERROR_ALREADY_EXISTS
        return True
    window = ctypes.windll.user32.FindWindowW(None, identity.name())
    if window:
        ctypes.windll.user32.ShowWindow(window, 9)
        ctypes.windll.user32.SetForegroundWindow(window)
    return False


def main() -> int:
    if not _only_one():
        return 0
    try:
        import webview
    except ImportError:
        print("pywebview is not installed. Run .\\setup.ps1")
        return 1
    if sys.platform == "win32":  # the window draws all the time: the voice must always get the processor first
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)  # below normal
    api = Api()
    api.first = next((a for a in sys.argv[1:] if a == "settings"), "")
    if api.first:
        appdata.use("settings")
    window = webview.create_window(identity.name(), html=page(), js_api=api, width=1100, height=720, min_size=(420, 520), background_color="#08090a")
    api.on_change = lambda: window.set_title(identity.name())
    webview.start()
    return 0


if __name__ == "__main__":
    sys.exit(main())
