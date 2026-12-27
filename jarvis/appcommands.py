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
    if not page:
        return appwindow.bring_up()
    said = f"The {PAGES[page]} page is in the app now."
    return res.ok(said, "started the app", say=said) if appwindow.launch() else res.failed("I could not start the app.", "it did not start", "the app program")


def _show_all(everything):
    appdata.show_all(everything)
    said = "The app shows everything now." if appdata.state()["all"] else "The app shows only what you have used."
    return res.ok(said, "read the setting back", say=said)


def _camera_in_app():
    from . import appwindow, camera
    line = camera.turn_on()
    appwindow.bring_up()
    return line


def job(t: str, original: str = ""):
    if re.fullmatch(r"(?:open|show|turn on|start) (?:the |my )?(?:web ?)?cam(?:era)? (?:in|on) (?:the )?(?:jarvis(?: app)?|your app|the app|app)", t):
        return _camera_in_app
    m = re.fullmatch(r"(?:open|show) (?:up )?(?:the )?(?:jarvis(?: app)?|your app|the app)(?: for me)?(?: please)?", t) or \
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
