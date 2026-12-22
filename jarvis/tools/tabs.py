"""Browser tabs by name (Edge, Chrome, Brave), including tabs that are not in front. Reads the tab list from the screen,
switches to each one, checks the window title, and only then closes it. A tab that does not match is never closed."""
import re
import sys

from .. import config, overlay, sight, stopflag, winfocus
from ..confirm import permission
from . import pc

_SUFFIX = re.compile(r"\s*[-–]\s*(memory usage|part of group|audio playing|muted|pinned|sleeping).*$", re.I)


def _name(element) -> str:
    return _SUFFIX.sub("", element[3]).strip()


def _plain(text) -> str:
    return " ".join((text or "").lower().replace("\u200b", "").split())


def read_tabs():
    """The tab items of the browser window in front, left to right (a fresh look: positions move when a tab closes)."""
    if sys.platform == "win32" and not config.UNDER_TEST:
        winfocus.focus(winfocus.is_browser)
    pc._read_screen(False, pc.LOOK_CHARS)
    title = _plain(sight.foreground_title())
    found = [e for e in pc._elements if e[2] == "tab item" and (not e[5] or _plain(e[5]) == title or winfocus.is_browser(e[5]))]
    return sorted(found, key=lambda e: (e[1], e[0]))


def matches(tabs, wanted: str):
    """The tabs that fit `wanted`, taking only the best kind of fit: the exact title, else starting with it, else containing it."""
    w = _plain(wanted)
    w = re.sub(r"\s+tab$", "", w)
    for fits in (lambda t: t == w, lambda t: t.startswith(w), lambda t: w in t):
        hit = [e for e in tabs if w and fits(_plain(_name(e)))]
        if hit:
            return hit
    return []


def _in_front(name: str) -> bool:
    """The page in front is this tab: its title starts with the tab's name (the browser's own name does not count)."""
    return bool(name) and _plain(pc.page_title(sight.foreground_title())).startswith(_plain(name)[:40])


def switch_to(name: str) -> bool:
    """Bring the tab called `name` to the front. True only when the window title says so."""
    if _in_front(name):
        return True
    tab = next((e for e in read_tabs() if _name(e) == name), None)
    if tab is None:
        return False
    before = pc._pic_now
    if pc._call("Click", {"loc": [tab[0], tab[1]], "button": "left", "clicks": 1}).startswith(pc._BLOCKED):
        return False
    pc.wait_for_change(before, 0.5)
    return _in_front(name)


def close(wanted, front_title: str = "", tabs=None) -> str:
    """Close one tab for each name in `wanted`. Asks once for all the doubtful ones together."""
    if overlay.show_me_on():
        return "Show-me mode is on, so I closed nothing. Tell the user to click the x on each tab, or press ctrl+w."
    tabs = read_tabs() if tabs is None else tabs
    if not tabs:
        if front_title:
            return f'The tab in front is "{front_title}", not "{wanted[0]}". I did not close anything.'
        return "Closed 0 tabs: I could not read the browser's tab list. Is the browser open?"
    original = next((_name(e) for e in tabs if _in_front(_name(e))), "")
    targets, missing, doubtful = [], [], []
    for name in wanted:
        hit = [e for e in matches(tabs, name) if _name(e) not in targets]
        if not hit:
            missing.append(name)
            continue
        titles = [_name(e) for e in hit]
        if len(hit) > 1 and len(set(titles)) > 1:
            doubtful.append(f"{len(hit)} tabs match {name}")
        targets += titles
    unsaved = [t for t in targets if pc._unsaved_risk(t)]
    if unsaved:
        doubtful.append("these may have text you have not saved: " + ", ".join(t[:40] for t in unsaved))
    if doubtful:  # one question for everything that is not certain
        listed = ", ".join(t[:40] for t in targets)
        if (refused := permission(f"Close {listed}? ({'; '.join(doubtful)})")) is not None:
            return refused
    closed, stuck = 0, []
    for title in targets:
        if (stopped := stopflag.refusal()) is not None:
            return f"Closed {closed} tabs, then stopped. {stopped}"
        if not switch_to(title) or pc._call("Shortcut", {"shortcut": "ctrl+w"}).startswith(pc._BLOCKED):
            stuck.append(title[:40])
            continue
        closed += 1
        if title == original:
            original = ""
        pc.wait_for_change(pc._pic_now, 0.3)
    if original:
        switch_to(original)
    report = f"Closed {closed} tab{'' if closed == 1 else 's'}."
    if missing:
        report += " I could not find " + " or ".join(missing) + "."
    if stuck:
        report += " I could not switch to " + ", ".join(stuck) + ", so I left it open."
    return report


def pc_tabs(action: str, names: list[str] = None) -> str:
    """Work with browser tabs by name, also tabs that are not in front. Give EVERY tab name in ONE call.

    Args:
        action: 'close' (the named tabs), 'switch' (go to the first named tab), 'close_right' (close every tab to the right of the one in front), 'close_duplicates', or 'reopen' (the last closed tab).
        names: Words from the tab titles, for example ['Speedtest', 'GitHub'].
    """
    action, names = (action or "").strip().lower(), [str(n) for n in (names or []) if str(n).strip()]
    if (stopped := stopflag.refusal()) is not None:
        return stopped
    if overlay.show_me_on():
        return "Show-me mode is on, so I touched no tab. Tell the user what to click."
    if action == "reopen":
        if sys.platform == "win32" and not winfocus.focus(winfocus.is_browser):
            return "I could not bring a browser to the front, so I did not press anything."
        result = pc._call("Shortcut", {"shortcut": "ctrl+shift+t"})
        return result if result.startswith(pc._BLOCKED) else "Reopened the last closed tab."
    if action in ("close", "switch") and not names:
        return "Tell me which tabs, for example 'Gmail'."
    if action == "close":
        return close(names)
    tabs = read_tabs()
    if action == "switch":
        hit = matches(tabs, names[0])
        if not hit:
            return f"I could not find a tab called {names[0]}."
        return f"Switched to {_name(hit[0])}." if switch_to(_name(hit[0])) else f"I could not switch to {names[0]}."
    if action in ("close_right", "close_duplicates"):
        if not tabs:
            return "Closed 0 tabs: I could not read the browser's tab list."
        if action == "close_right":
            here = next((i for i, e in enumerate(tabs) if _in_front(_name(e))), None)
            if here is None:
                return "Closed 0 tabs: I could not tell which tab is in front."
            extra = [_name(e) for e in tabs[here + 1:]]
        else:
            seen, extra = set(), []
            for e in tabs:
                extra += [_name(e)] if _name(e) in seen else []
                seen.add(_name(e))
        if not extra:
            return "Closed 0 tabs: there was nothing to close."
        if (refused := permission(f"Close {len(extra)} tabs: {', '.join(t[:30] for t in extra)}?")) is not None:
            return refused
        closed = 0
        for title in extra:
            current = read_tabs()
            same = [e for e in current if _name(e) == title]
            if not same or stopflag.refusal() is not None:
                continue
            tab = same[-1]  # the right-most one: for duplicates the first stays
            pc._call("Click", {"loc": [tab[0], tab[1]], "button": "left", "clicks": 1})
            pc.wait_for_change(pc._pic_now, 0.3)
            if _in_front(title) and not pc._call("Shortcut", {"shortcut": "ctrl+w"}).startswith(pc._BLOCKED):
                closed += 1
        return f"Closed {closed} tab{'' if closed == 1 else 's'}."
    return "Say close, switch, close_right, close_duplicates or reopen."
