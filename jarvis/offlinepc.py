"""Clicking and typing by NAME, with no model: "click Save", "type hello in the search box".

The element list comes from Windows UI Automation (it works offline). Only an exact, single match is used; the click and the
typing go through the same guarded tools as always (yes/no for risky ones, never passwords)."""
import re

from . import config, connectivity


def _tools():
    from .tools import pc
    return pc


def _matches(name, kinds=None):
    pc = _tools()
    wanted = name.lower().strip()
    found = [e for e in pc._elements if e[3].lower().strip() == wanted and (kinds is None or e[2] in kinds)]
    return found or [e for e in pc._elements if e[3].lower().startswith(wanted) and (kinds is None or e[2] in kinds)]


def _offline():
    return config.FORCE_OFFLINE or not connectivity.reachable(timeout=0.5)


def job(t):
    click = re.fullmatch(r"(?:click|press|tap)(?: on)?(?: the)? (.+?)(?: button| link| tab| menu)?", t)
    typed = re.fullmatch(r"type (.+) (?:in|into)(?: the)? (.+?)(?: box| field)?", t)
    if not (click or typed) or not config.PC_CONTROL:
        return None
    return lambda: _click_or_type(click, typed)


def run(t):
    todo = job(t)
    return todo() if todo else None


def _click_or_type(click, typed):
    pc = _tools()
    if err := pc.look_again():
        return f"I could not read the screen, so nothing was done. {err}" if _offline() else None
    name = click.group(1) if click else typed.group(2)
    found = _matches(name)
    if len(found) == 1:
        x, y = found[0][0], found[0][1]
        result = pc.pc_click(x, y) if click else pc.pc_type(typed.group(1), x, y)
        return result.split("\n\nScreen now")[0]
    if not _offline():
        return None  # the model can use more context than a name
    if found:
        return f"There are {len(found)} things called {name}. Say which window, or click it yourself."
    return f"I cannot find {name} on the screen, so I did nothing."
