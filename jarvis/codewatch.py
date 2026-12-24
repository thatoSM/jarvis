"""Tells you when the code on disk is newer than the Jarvis that is running (after a `git pull` or an update), and restarts him on request.

WHY: after a pull, the running Jarvis still has the OLD code in memory, so a fix looks like it did nothing.
How: the newest modified time of every .py file (and requirements.txt) is remembered at start-up. If it grows later, the code changed."""
import os
import subprocess
import sys
import threading
import time

from . import config, identity, status
from .winproc import NO_WINDOW

RESTART_EXIT = 75  # "restart me": the tray supervisor (autostart.py) starts a new Jarvis at once, without counting a crash
CHECK_SECONDS = 30.0
IDLE_SECONDS = 10.0  # he only speaks the notice after this long with nobody talking
_started = None


def snapshot(root=None):
    """The newest modified time (seconds) of the code. Missing files are skipped; never raises."""
    root = root or config.ROOT
    newest = 0.0
    try:
        for path in list((root / "jarvis").rglob("*.py")) + [root / "requirements.txt"]:
            try:
                newest = max(newest, path.stat().st_mtime)
            except OSError:
                pass
    except OSError:
        pass
    return newest


def mark_started(root=None):
    global _started
    _started = snapshot(root)


def is_stale(root=None):
    """True when some code file changed after Jarvis started (1 s of slack for file-system clocks)."""
    if _started is None:
        return False
    return snapshot(root) > _started + 1.0


def supervised():
    return os.getenv("JARVIS_SUPERVISED") == "1"  # set by the tray supervisor


def restart_now(argv=None, popen=subprocess.Popen, exit_=os._exit):
    """End this process so a new one runs the new code. Under the tray supervisor: exit code 75 and the supervisor restarts us.
    By hand (run.ps1): start `python -m jarvis` with the same options, then exit (the OS drops our single-instance lock)."""
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        sys.stdout.flush()
    except Exception:
        pass
    if supervised():
        exit_(RESTART_EXIT)
        return
    popen([sys.executable, "-m", "jarvis", *argv], creationflags=NO_WINDOW)
    exit_(0)


def restart_soon(seconds=3.0, **kw):
    """Restart after a short delay, so the spoken 'restarting' can finish first."""
    timer = threading.Timer(seconds, restart_now, kwargs=kw)
    timer.daemon = True
    timer.start()
    return timer


NOTICE = ("My code on disk is newer than the version I am running. Say restart yourself, and I will start again with the new code.")


def watch(announce, idle=lambda: status.read(max_age=None) in (None, "idle"), sleep=time.sleep, clock=time.monotonic, root=None, stop=lambda: False):
    """Loop (run it on a daemon thread): once the code is stale and Jarvis has been idle for IDLE_SECONDS, call announce(NOTICE) ONCE
    per change. `announce` speaks and prints it. Never raises: a missing notice must not stop Jarvis."""
    told_for = 0.0
    idle_since = None
    while not stop():
        sleep(CHECK_SECONDS)
        try:
            if not is_stale(root):
                continue
            current = snapshot(root)
            if current == told_for:
                continue
            if not idle():
                idle_since = None
                continue
            idle_since = idle_since if idle_since is not None else clock()
            if clock() - idle_since >= IDLE_SECONDS:
                told_for = current
                announce(NOTICE)
        except Exception as err:
            print(f"(code check skipped: {err})")


def watch_identity(restart=restart_now, idle=lambda: status.read(max_age=None) in (None, "idle"), sleep=time.sleep,
                   stop=lambda: False):
    """A new name or voice (chosen in the app): start again as soon as nobody is talking."""
    seen = identity.signature()
    while not stop():
        sleep(1.0)
        now = identity.signature()
        if now == seen:
            continue
        old = identity.data()
        new = identity.reload()
        if all(old.get(k) == new.get(k) for k in ("name", "voice", "offline_voice", "aliases")):
            seen = now
        elif idle():
            print("[identity] name or voice changed: starting again")
            restart()
            return
        else:
            identity._current = old  # still talking: look again in a second, as the old one


def start(speaker=None):
    """Remember the code as it is now and start the background check."""
    mark_started()
    threading.Thread(target=watch_identity, name="identity-watch", daemon=True).start()

    def announce(text):
        print(f"Jarvis: {text}")
        if speaker:
            speaker.speak(text)
            speaker.wait()

    threading.Thread(target=watch, args=(announce,), name="code-watch", daemon=True).start()
