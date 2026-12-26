"""Update Jarvis from the tray icon ("Update Jarvis"): pull the new code, restart, and CONFIRM he is running again.
If he does not come back, the old code is put back (git reset to the commit we started from) and he is restarted again.
It never touches files you changed: with local changes it refuses and says so.

run_update() takes small functions for everything it does (run a command, restart, ask the status), so tests need no git and no tray."""
import subprocess
import sys
import time

from . import config
from .winproc import NO_WINDOW

ROOT = config.ROOT


def _git(*args, runner=None):
    runner = runner or subprocess.run
    out = runner(["git", *args], cwd=str(ROOT), capture_output=True, text=True, timeout=120, creationflags=NO_WINDOW)
    return out.returncode, (out.stdout or "").strip(), (out.stderr or "").strip()


def run_update(restart, running, say=print, git=None, pip=None, sleep=time.sleep, clock=time.monotonic, wait=60.0, stable=10.0, after_ok=None):
    """Returns (ok, one sentence for the user). restart() asks the supervisor to restart Jarvis; running() says whether he is up."""
    git = git or _git
    code, dirty, _ = git("status", "--porcelain")
    if code != 0 and (ROOT / "install.ps1").exists() and not (ROOT / ".git").exists():
        return False, "To update this copy, run the install line from the README again. Your key, settings and data are kept."
    if code != 0:
        return False, "I cannot update: git did not answer. Is this the Jarvis folder from GitHub?"
    if dirty:
        return False, "I did not update: there are changes in the Jarvis folder that are not saved in git, and I will not overwrite your files."
    code, old, _ = git("rev-parse", "HEAD")
    if code != 0:
        return False, "I cannot update: git could not read the current version."
    code, _out, err = git("pull", "--ff-only")
    if code != 0:
        return False, f"I could not update: {err.splitlines()[-1][:120] if err else 'git pull failed'}."
    code, new, _ = git("rev-parse", "HEAD")
    if new == old:
        return True, "Jarvis is already up to date."
    code, changed, _ = git("diff", "--name-only", old, new)
    if "requirements.txt" in changed.split() and pip is not None:
        say("[update] installing the new libraries ...")
        ok = pip()
        if not ok:
            git("reset", "--hard", old)
            return False, "The update needed new libraries and they did not install, so I put the old version back."
    say("[update] restarting Jarvis ...")
    restart()
    if _came_back(running, sleep, clock, wait, stable):
        if after_ok is not None:
            after_ok()  # e.g. run the checks, but only when the PC is idle (jarvis/checkall.py --when-idle)
        return True, "Jarvis updated and is running again."
    say("[update] he did not come back: putting the old version back")
    git("reset", "--hard", old)
    restart()
    back = _came_back(running, sleep, clock, wait, stable)
    return False, "The update did not start, so I put the old version back" + (" and he is running again." if back else ", but he did not start either: open the log from the tray icon.")


def _came_back(running, sleep, clock, wait, stable):
    """Up, and still up `stable` seconds later (a crash at start-up would show as down again)."""
    end = clock() + wait
    while clock() < end:
        if running():
            sleep(stable)
            return bool(running())
        sleep(0.5)
    return False


def pip_install():
    out = subprocess.run([sys.executable, "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")], capture_output=True, text=True, timeout=1800, creationflags=NO_WINDOW)
    return out.returncode == 0
