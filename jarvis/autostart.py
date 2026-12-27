"""Start Jarvis by itself when you log in, with a little tray icon (bottom-right of the taskbar).

How it fits together:
  Task Scheduler (install-autostart.ps1) -> pythonw.exe -m jarvis.autostart   (no console window)
      this "supervisor" owns the tray icon and starts Jarvis itself as a child process:  python -m jarvis --wake
  Tray menu: Open log / Restart Jarvis / Quit.   Log: logs\\autostart.log (supervisor AND Jarvis write there).
WHY a separate supervisor and not Jarvis itself: Restart and Quit must work even when Jarvis is stuck or crashed,
and a crashed Jarvis can be started again without the tray icon disappearing.

  pythonw.exe -m jarvis.autostart           run (what Task Scheduler does)
  python -m jarvis.autostart --no-tray      same, without the tray icon (for tests and servers)
  python -m jarvis.autostart --stop         stop a running supervisor and its Jarvis (uninstall-autostart.ps1 uses it)
"""
import logging
import logging.handlers
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import appwindow, identity, features, codewatch, gamemode, quiet, runtime, status, look
from .winproc import NO_WINDOW

ROOT = Path(__file__).resolve().parent.parent
LOG_PATH = Path(os.getenv("JARVIS_AUTOSTART_LOG") or ROOT / "logs" / "autostart.log")
SUPERVISOR_LOCK = Path(os.getenv("JARVIS_AUTOSTART_LOCK") or ROOT / "data" / "autostart.lock")
JARVIS_LOCK = runtime.LOCK_PATH

BACKOFF = (5, 10, 20, 40, 60)  # seconds to wait before starting a crashed Jarvis again
FAST_CRASH_SECONDS = 60  # a Jarvis that dies sooner than this counts as a "fast crash"
MAX_FAST_CRASHES = 5  # then something is really wrong: only one try every SLOW_RETRY seconds, and the log says why
SLOW_RETRY = 600
BLOCKED_RETRY = 5  # another Jarvis has the microphone (a test, or one you started by hand): look again this often
CREATE_NO_WINDOW = 0x08000000  # Windows: no console window for the child

log = logging.getLogger("jarvis.autostart")


# ---------- logging ----------
class _LogStream:
    """pythonw.exe has no console, so sys.stdout is None and a plain print() would crash. This sends prints to the log."""

    def __init__(self, level):
        self.level = level
        self._buffer = ""

    def write(self, text):
        self._buffer += text
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            if line.strip():
                log.log(self.level, line.rstrip())
        return len(text)

    def flush(self):
        pass

    def isatty(self):
        return False


def setup_logging(path=LOG_PATH, capture_prints=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Rotating: at most 3 x 512 KB on disk, so the log can never fill the drive
    handler = logging.handlers.RotatingFileHandler(path, maxBytes=512 * 1024, backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S"))
    for old in log.handlers:
        old.close()
    log.handlers[:] = [handler]
    log.setLevel(logging.INFO)
    log.propagate = False
    if capture_prints is None:
        capture_prints = sys.stdout is None or sys.stderr is None  # only under pythonw
    if capture_prints:
        sys.stdout, sys.stderr = _LogStream(logging.INFO), _LogStream(logging.ERROR)
    return path


# ---------- the child process ----------
def child_command():
    """The command that runs Jarvis. JARVIS_AUTOSTART_CMD (a JSON list) replaces it: tests use a harmless sleeping script."""
    override = os.getenv("JARVIS_AUTOSTART_CMD")
    if override:
        import json
        return json.loads(override)
    # --dashboard: speak a short system summary once Jarvis is ready (jarvis/dashboard)
    return [sys.executable, "-m", "jarvis", "--wake", "--dashboard"]


def kill_tree(pid, grace=3.0):
    """Stop a process and everything it started. WHY a tree: on Windows the venv's python.exe is only a launcher
    that starts the real python, so ending the launcher alone would leave Jarvis (and his microphone) running."""
    import psutil
    try:
        root = psutil.Process(pid)
        procs = root.children(recursive=True) + [root]
    except psutil.NoSuchProcess:
        return
    for proc in procs:
        try:
            proc.terminate()
        except psutil.NoSuchProcess:
            pass
    _, alive = psutil.wait_procs(procs, timeout=grace)
    for proc in alive:
        try:
            proc.kill()
        except psutil.NoSuchProcess:
            pass


class Supervisor:
    """Keeps one Jarvis running. Statuses: starting, running, waiting (before a restart), stopped, blocked."""

    def __init__(self, popen=subprocess.Popen, kill=kill_tree, sleep=time.sleep, clock=time.monotonic,
                 jarvis_lock=None, on_status=None, log_path=LOG_PATH):
        self.popen, self.kill, self.sleep, self.clock = popen, kill, sleep, clock
        self.jarvis_lock = Path(jarvis_lock or JARVIS_LOCK)
        self.on_status = on_status or (lambda status, text: None)
        self.log_path = Path(log_path)
        self.status = "starting"
        self.child = None
        self.fast_crashes = 0
        self.after_crash = False  # the next Jarvis replaces one that crashed: it must not repeat the start-up summary
        self._wake = threading.Event()  # set to cut a wait short (restart or quit)
        self._quit = False
        self._restart = False
        self._thread = None
        self._lock = threading.Lock()

    def _set(self, status, text):
        self.status = status
        log.info(text)
        self.on_status(status, text)

    # -- public controls (tray menu calls these from its own thread) --
    def start(self):
        self._thread = threading.Thread(target=self._run, name="supervisor", daemon=True)
        self._thread.start()

    def restart(self):
        log.info("Restart requested from the tray")
        self.fast_crashes = 0
        self._restart = True
        self._wake.set()
        if self._thread is not None and not self._thread.is_alive() and not self._quit:
            log.warning("The supervisor had stopped working: starting it again")
            self.start()

    def _stop_other(self):
        """Restart means restart: a Jarvis this tray did not start (by hand, or left over) holds the microphone. Stop it.
        WHY (27 Dec 07:33): the tray only waited for it to close, so Restart wrote one log line and did nothing."""
        holder = runtime.lock_holder(self.jarvis_lock)
        if holder is None:
            return
        if holder.isdigit() and int(holder) != os.getpid() and self.is_jarvis(int(holder)):
            log.info("Stopping the other Jarvis (process id %s) so a new one can start", holder)
            self.kill(int(holder))
            self.status = "starting"  # so a failure to start is reported again
        else:
            log.warning("Another program holds Jarvis's lock (process id %s): close it in Task Manager, then Restart", holder or "?")
            self.status = "starting"

    @staticmethod
    def is_jarvis(pid):
        """A process id can be reused by Windows: only ever stop a Python that was started with jarvis."""
        import psutil
        try:
            return "jarvis" in " ".join(psutil.Process(pid).cmdline()[1:]).lower()
        except psutil.Error:
            return False

    def quit(self):
        log.info("Quit requested from the tray")
        self._quit = True
        self._wake.set()
        self._stop_child()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=10)

    def wait(self):
        """Block until the supervisor ends (headless mode). Short joins so Ctrl+C still works."""
        while self._thread and self._thread.is_alive():
            self._thread.join(timeout=0.5)

    # -- internals --
    def _stop_child(self):
        with self._lock:
            child, self.child = self.child, None
        if child is not None and child.poll() is None:
            self.kill(child.pid)
            try:
                child.wait(timeout=5)
            except Exception:
                pass

    def _spawn(self):
        # Someone started Jarvis by hand (or the previous one is still closing): do not start a second voice
        holder = runtime.lock_holder(self.jarvis_lock)
        if holder is not None:
            if self.status != "blocked":  # said once, not at every look
                self._set("blocked", f"Another Jarvis is already running (process id {holder or '?'}). I start again when it closes.")
            return False
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = child_command()
        status.clear()  # an old colour from the previous run must not show on the new one
        flags = NO_WINDOW
        # WHY a pipe and not the log file: two writers (this supervisor's rotating handler and the child) on one file broke
        # after the first rotation on Windows, and a child writing to a file buffers its prints for minutes (the log went
        # silent after a restart). Here ONE writer (this process) logs every line, and the child is told not to buffer.
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", "JARVIS_SUPERVISED": "1"}
        if self.after_crash:
            env["JARVIS_AFTER_CRASH"] = "1"
        self.after_crash = False
        try:
            self.child = self.popen(cmd, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, creationflags=flags, env=env)
        except OSError as err:
            self._set("stopped", f"Could not start Jarvis: {err}")
            return False
        self._pump(self.child)
        self._set("running", f"Started Jarvis (process id {self.child.pid})")
        return True

    @staticmethod
    def _pump(child):
        """Copy the child's output into the log, line by line, until it ends."""
        stream = getattr(child, "stdout", None)
        if stream is None:
            return

        def copy():
            try:
                for raw in iter(stream.readline, b""):
                    line = raw.decode("utf-8", "replace").rstrip()
                    if line:
                        log.info("%s", line)
            except (OSError, ValueError):
                pass  # the pipe closed with the child

        threading.Thread(target=copy, name="jarvis-log-pump", daemon=True).start()

    def _run(self):
        while not self._quit:
            try:
                self._supervise()
                return
            except Exception:  # an icon or log error must not end the thread: the tray would look alive and do nothing
                log.exception("The supervisor hit an error and carries on")
                self.sleep(BACKOFF[0])

    def _supervise(self):
        while not self._quit:
            asked, self._restart = self._restart, False
            self._wake.clear()
            if asked:
                self._stop_other()
            if self.child is not None and self.child.poll() is None:
                self._stop_child()  # only after an error above: never two
            if not self._spawn():
                if self.status == "blocked" and not self._quit:
                    self._wake.wait(timeout=BLOCKED_RETRY)
                    continue
                return
            started = self.clock()
            while not self._quit and not self._restart and self.child.poll() is None:
                self._wake.wait(timeout=1.0)
            if self._quit:
                return
            if self._restart:
                self._set("starting", "Restarting Jarvis")
                self._stop_child()
                continue
            code = self.child.returncode
            self.child = None
            if code == codewatch.RESTART_EXIT:  # Jarvis asked to restart (new code on disk): not a crash, no delay
                self._set("starting", "Restarting Jarvis with the new code")
                continue
            if code == 0:
                self._set("stopped", "Jarvis ended normally. Use Restart in the tray to start him again.")
                self._wake.wait()  # idle until Restart or Quit
                continue
            self.after_crash = True
            if self.clock() - started < FAST_CRASH_SECONDS:
                self.fast_crashes += 1
            else:
                self.fast_crashes = 0
            if self.fast_crashes >= MAX_FAST_CRASHES:
                self._set("stopped", f"Jarvis crashed {MAX_FAST_CRASHES} times in a row (last exit code {code}). Open the log for the cause. I try again in {SLOW_RETRY // 60} minutes, or when you choose Restart.")
                self._wake.wait(timeout=SLOW_RETRY)
                continue
            delay = BACKOFF[min(self.fast_crashes, len(BACKOFF)) - 1] if self.fast_crashes else BACKOFF[0]
            self._set("waiting", f"Jarvis exited with code {code}. Starting again in {delay} s")
            self._wake.wait(timeout=delay)


# ---------- tray icon ----------
# What Jarvis is doing while he runs (read from data/state.txt, see jarvis/status.py)
STATE_COLORS = {"idle": (139, 148, 158), "listening": (46, 160, 67), "thinking": (47, 129, 247), "speaking": (240, 136, 62), "reconnecting": (245, 185, 66)}
COLORS = {"running": (46, 160, 67), "starting": (210, 153, 34), "waiting": (210, 153, 34),
          "stopped": (139, 148, 158), "blocked": (218, 54, 51)}


LOOK_COLORS = {"listening": look.NORMAL, "thinking": look.NORMAL, "speaking": look.NORMAL, "reconnecting": look.NORMAL, "running": look.NORMAL,
               "waiting": look.NEEDS_YES, "starting": look.NEEDS_YES, "problem": look.PROBLEM, "blocked": look.PROBLEM}


def make_icon_image(status="running", size=64):
    """A round coloured dot with a white J. Drawn in code, so there is no image file to ship or lose."""
    from PIL import Image, ImageDraw
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    if look.classic():
        color = STATE_COLORS.get(status) or COLORS.get(status, COLORS["stopped"])
        draw.ellipse((2, 2, size - 2, size - 2), fill=color + (255,))
        draw.text((size * 0.38, size * 0.25), "J", fill=(255, 255, 255, 255))
        return image
    color = LOOK_COLORS.get(status, look.BORDER)  # idle and stopped: the quiet dark dot
    draw.ellipse((2, 2, size - 2, size - 2), fill=color, outline=look.TEXT, width=max(2, size // 24))
    draw.text((size * 0.38, size * 0.25), "J", fill=look.BACKGROUND if color != look.BORDER else look.TEXT)
    return image


def open_log(path=LOG_PATH):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(exist_ok=True)
    if hasattr(os, "startfile"):
        os.startfile(str(path))  # opens in Notepad (or whatever .log is set to)
    else:
        subprocess.Popen(["xdg-open", str(path)], creationflags=NO_WINDOW)


def run_tray(supervisor, pystray=None, image_factory=make_icon_image, opener=open_log, captions=None):
    """Show the tray icon and block until Quit. pystray's `icon.run()` must be on the main thread on Windows."""
    if pystray is None:
        import pystray
    if captions is None:
        from . import captions  # light import: tkinter is only loaded when the bar opens
    icon = pystray.Icon("jarvis", image_factory("starting"), identity.show("Jarvis: starting"))

    def refresh(status, text):
        icon.icon = image_factory(status)
        icon.title = identity.show(f"Jarvis: {status}")

    def run_checks_if_idle():
        """After an update: run checkall, but only when nobody has used the PC for 5 minutes (it plays sounds and moves the mouse)."""
        subprocess.Popen([sys.executable, "-m", "jarvis.checkall", "--when-idle", "--no-wait"], cwd=str(ROOT),
                         creationflags=NO_WINDOW)

    def do_update(icon_):
        """Pull, restart, confirm he is running again (rolls back by itself when he is not). The answer shows as a notification."""
        from . import update
        icon_.notify(identity.show("Updating Jarvis ..."), identity.name())
        before = {"pid": supervisor.child.pid if supervisor.child is not None else None}

        def up():  # a NEW Jarvis process, still alive (the old one is not "back")
            child = supervisor.child
            return supervisor.status == "running" and child is not None and child.poll() is None and child.pid != before["pid"]

        def restart():
            supervisor.restart()
            before["pid"] = before["pid"]  # the rollback restart is judged against the pid we started from, too

        try:
            ok, sentence = update.run_update(restart, up, say=log.info, pip=update.pip_install, after_ok=run_checks_if_idle)
        except Exception as err:
            ok, sentence = False, f"The update failed: {err}"
        log.info("update: %s", sentence)
        icon_.notify(identity.show(sentence), identity.name())

    def quit_it(icon_, item=None):
        supervisor.quit()
        icon_.stop()

    def build_menu():
        app_item = [pystray.MenuItem(identity.show("Open Jarvis"), lambda icon_, item=None: appwindow.launch())] if features.on("app") else []  # off: the menu is as before
        game_item = [pystray.MenuItem("Game mode", lambda icon_, item=None: gamemode.set_on(not gamemode.active()),
                                      checked=lambda item: gamemode.active())] if features.on("rules") else []
        icon.menu = pystray.Menu(
            *app_item,
            *game_item,
            pystray.MenuItem("Do not disturb", lambda icon_, item=None: quiet.set_dnd(not quiet.dnd_on()), checked=lambda item: quiet.dnd_on()),
            pystray.MenuItem("Open log", lambda icon_, item=None: opener()),
            pystray.MenuItem(identity.show("Restart Jarvis"), lambda icon_, item=None: supervisor.restart()),
            pystray.MenuItem(identity.show("Update Jarvis"), lambda icon_, item=None: threading.Thread(target=do_update, args=(icon_,), daemon=True, name="update").start()),
            # Jarvis is a separate process, so the choice travels in a small file that the caption bar re-reads (no restart)
            pystray.MenuItem("Show captions", lambda icon_, item=None: captions.toggle(), checked=lambda item: captions.is_enabled()),
            pystray.MenuItem("Quit", quit_it),
        )

    build_menu()
    supervisor.on_status = refresh
    stop_poll = threading.Event()

    def poll_state():
        """While Jarvis runs, colour the icon by what he is doing: grey idle, green listening, blue thinking, orange speaking."""
        shown, named = None, identity.signature()
        while not stop_poll.wait(0.4):
            if identity.signature() != named:  # a new name: the menu and tooltip follow at once
                named, shown = identity.signature(), None
                identity.reload()
                build_menu()
                getattr(icon, "update_menu", lambda: None)()
                icon.title = identity.show("Jarvis: running")
            if supervisor.status != "running":
                shown = None
                continue
            state = status.read() or "idle"
            if state != shown:
                shown = state
                icon.icon = image_factory(state)
                icon.title = identity.show(f"Jarvis: {state}")

    supervisor.start()
    threading.Thread(target=poll_state, daemon=True, name="tray-state").start()
    try:
        icon.run()
    finally:
        stop_poll.set()


# ---------- command line ----------
def stop_running(lock=SUPERVISOR_LOCK, kill=kill_tree):
    """Stop the supervisor that holds `lock` (and its Jarvis). Returns a message for the user."""
    holder = runtime.lock_holder(lock)
    if holder is None:
        return "The Jarvis autostart is not running."
    if holder.isdigit():
        kill(int(holder))
        return f"Stopped the Jarvis autostart (process id {holder}) and the Jarvis it started."
    return "The Jarvis autostart is running but its process id is unknown: end 'pythonw.exe' in Task Manager."


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    unknown = [a for a in argv if a not in ("--no-tray", "--stop")]
    if unknown:
        print(f"Unknown option: {' '.join(unknown)}\nValid options: --no-tray --stop")
        return 2
    if "--stop" in argv:
        print(stop_running())
        return 0
    setup_logging()
    log.info("=== Jarvis autostart starting (python %s) ===", sys.version.split()[0])
    try:
        lock = runtime.single_instance(SUPERVISOR_LOCK)  # keep referenced: the lock lives as long as this variable
    except runtime.AlreadyRunning as other:
        log.warning("Autostart is already running (process id %s). This copy is stopping.", other or "?")
        return 0
    supervisor = Supervisor()
    try:
        if "--no-tray" in argv:
            supervisor.start()
            supervisor.wait()
        else:
            try:
                run_tray(supervisor)
            except ImportError as err:  # pystray or Pillow missing: Jarvis is more important than the icon
                log.error("No tray icon (%s). Install it with: pip install pystray pillow. Running without it.", err)
                supervisor.start()
                supervisor.wait()
    except KeyboardInterrupt:
        pass
    finally:
        supervisor.quit()
        lock.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
