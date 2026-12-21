import re
import shutil
import subprocess
import webbrowser

from .. import actionlog, names
from ..confirm import destructive
from ..winproc import NO_WINDOW

# Any app can be opened now, but the model never supplies a command line: only a plain app NAME that
# Windows' own "start" resolves (Start Menu / App Paths). Shells and system editors stay blocked.
BLOCKED_APPS = {
    "cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh", "pwsh.exe", "terminal", "windows terminal", "wt", "wt.exe",
    "command prompt", "regedit", "regedit.exe", "registry editor", "mmc", "diskpart", "run", "bash", "wsl", "wsl.exe",
    "msiexec", "mshta", "wscript", "cscript", "rundll32", "schtasks", "taskschd.msc", "gpedit.msc",
}
# Opening any installed app is harmless (close it again), so none asks. Shells and system tools are blocked above; risky things ASK later
# at the action itself (send, delete, install, settings...).
EASY_APPS = {
    "chrome": "chrome", "google chrome": "chrome", "edge": "msedge", "microsoft edge": "msedge", "firefox": "firefox",
    "brave": "brave", "file explorer": "explorer", "explorer": "explorer",
}
# Names that Start Menu search understands but are not their program name
ALIASES = {"notepad": "notepad", "calculator": "calc", "calc": "calc", "paint": "mspaint", "word": "winword", "excel": "excel",
           "powerpoint": "powerpnt", "visual studio code": "code", "vs code": "code", "settings": "ms-settings:"}
_PLAIN_NAME = re.compile(r"^[\w .\-+()']{1,60}$")  # no & | < > ^ % quotes or path tricks: cmd would treat them as commands


def _check_app(app_name: str):
    key = app_name.strip().lower()
    if key in BLOCKED_APPS or key.removesuffix(".exe") in BLOCKED_APPS:
        return f"I won't open '{app_name}': command lines and system tools stay closed to me."
    if not _PLAIN_NAME.match(app_name.strip()):
        return f"'{app_name}' is not a plain app name, so I won't open it."


def _needs_question(app_name: str) -> bool:
    return False


@destructive("Open {app_name}?", precheck=_check_app, ask_if=lambda app_name: _needs_question(app_name))  # late lookup: tests can switch the question back on
def open_app(app_name: str) -> str:
    """Open an application on the user's PC by its name, like 'notepad', 'chrome', 'spotify' or 'word'.

    Args:
        app_name: The plain name of the app, as it appears in the Start Menu.
    """
    key = app_name.strip().lower()
    target = EASY_APPS.get(key) or ALIASES.get(key)
    if not target:
        listed = names.installed()
        verdict, found = names.resolve(app_name, listed + list(EASY_APPS) + list(ALIASES))
        if verdict == "ask":
            question = names.ask(found, open_app)
            return f"Nothing was opened. Ask the user exactly this: {question}"
        if verdict == "unknown" and len(listed) >= names.FULL_LIST and not shutil.which(key):
            return f"Nothing was opened: there is no app called {app_name} on this PC. Ask the user to say the name again."
        key = found.lower() if verdict == "act" else key
        target = EASY_APPS.get(key) or ALIASES.get(key) or (found if verdict == "act" else app_name.strip())
    try:
        # 'start' (via cmd) finds apps on the Windows PATH/App Paths/Start Menu; no shell=True, and the name
        # was checked above to contain no characters that cmd treats as commands.
        subprocess.Popen(["cmd", "/c", "start", "", target], creationflags=NO_WINDOW)
    except OSError as err:
        return f"Couldn't open {key}: {err}"
    actionlog.record(f"opened {key}", cannot=f"I did not close {key}; close it yourself if you do not want it.")
    return f"Opened {key}."


def _check_url(url: str):
    if not re.match(r"^https?://[^\s]+$", url.strip(), re.I):
        return "I can only open web addresses that start with http:// or https://."


def open_website(url: str) -> str:
    """Open a web address in the user's normal browser. Use this to go to a site, then pc_look to see the page.

    Args:
        url: The full address, starting with https://
    """
    if problem := _check_url(url):  # opening a page is reversible (close the tab), so no yes/no, but only real web addresses
        return problem
    if not webbrowser.open(url.strip()):  # False = this PC has no browser it can start: say so instead of claiming it opened
        return "I could not start a web browser on this PC, so nothing opened."
    actionlog.record(f"opened {url.strip()[:60]}", cannot="Close that browser tab if you do not want it.")
    return f"Opened {url.strip()} in the browser. Wait a moment, then use pc_look."
