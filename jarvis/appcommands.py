"""Voice commands of the app (only while the app is switched on)."""
import re

from . import appdata
from . import result as res

PAGES = {"pc": "pc", "p c": "pc", "computer": "pc", "history": "history", "logs": "logs", "log": "logs", "memory": "memory",
         "settings": "settings", "help": "help", "phone": "phone"}


def try_local(t: str, original: str = ""):
    from . import appwindow
    m = re.fullmatch(r"(?:open|show) (?:the )?(?:jarvis(?: app)?|your app|the app)", t) or \
        re.fullmatch(r"(?:open|show)(?: the)? (pc|p c|computer|history|logs?|memory|phone|settings|help) (?:page|in (?:the )?(?:app|jarvis))", t)
    if m:
        if m.groups() and m.group(1):
            appdata.use(PAGES[m.group(1)])
        said = "Opening Jarvis." if not (m.groups() and m.group(1)) else f"The {PAGES[m.group(1)]} page is in the app now."
        return res.ok(said, "started the app", say=said) if appwindow.launch() else res.failed("I could not start the app.", "it did not start", "the app program")
    m = re.fullmatch(r"(show everything|hide unused parts) in (?:the )?(?:app|jarvis)", t)
    if m:
        appdata.show_all(m.group(1) == "show everything")
        said = "The app shows everything now." if appdata.state()["all"] else "The app shows only what you have used."
        return res.ok(said, "read the setting back", say=said)
    return None
