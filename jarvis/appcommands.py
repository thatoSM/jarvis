"""Voice commands of the app (only while the app is switched on)."""
import re

from . import appdata
from . import result as res

PAGES = {"pc": "pc", "p c": "pc", "computer": "pc", "history": "history", "logs": "logs", "log": "logs", "memory": "memory", "rules": "rules",
         "settings": "settings", "help": "help", "phone": "phone", "storage": "storage",
         "fans": "fans", "fan": "fans", "privacy": "privacy"}


def _open_page(m):
    from . import appwindow
    page = m.group(1) if m.groups() else None
    if page:
        appdata.use(PAGES[page])
    said = f"The {PAGES[page]} page is in the app now." if page else "Opening Jarvis."
    return res.ok(said, "started the app", say=said) if appwindow.launch() else res.failed("I could not start the app.", "it did not start", "the app program")


def _show_all(everything):
    appdata.show_all(everything)
    said = "The app shows everything now." if appdata.state()["all"] else "The app shows only what you have used."
    return res.ok(said, "read the setting back", say=said)


def job(t: str, original: str = ""):
    m = re.fullmatch(r"(?:open|show) (?:the )?(?:jarvis(?: app)?|your app|the app)", t) or \
        re.fullmatch(r"(?:open|show)(?: the)? (pc|p c|computer|history|logs?|memory|rules|phone|storage|fans?|privacy|settings|help) (?:page|in (?:the )?(?:app|jarvis))", t)
    if m:
        return lambda: _open_page(m)
    m = re.fullmatch(r"(show everything|hide unused parts) in (?:the )?(?:app|jarvis)", t)
    if m:
        return lambda: _show_all(m.group(1) == "show everything")
    return None


def try_local(t: str, original: str = ""):
    todo = job(t, original)
    return todo() if todo else None
