"""Browser tabs by name (Edge, Chrome, Brave), including tabs that are not in front. Asks Windows (UI Automation) for the
tab list, selects a tab, checks the window title, and only then closes it. A tab that does not match is never closed."""
import difflib
import re
import sys
import time

from .. import chesspage, config, overlay, sight, stopflag, uia, winfocus
from ..confirm import permission
from .. import result as res
from ..tool_schema import as_list
from . import pc

# what the browser adds to a tab's name: "- Memory usage - 18.8 MB", "- Audio playing", "- Sleeping tab" ...
_SUFFIX = re.compile(r"\s*[-\u2013\u2014]\s*((high )?memory usage|part of (the )?group|audio playing|playing audio|(un)?muted|pinned|"
                     r"(inactive|sleeping) tab|sleeping|unloaded)\b.*$", re.I)


def _name(tab: str) -> str:
    return _SUFFIX.sub("", tab).strip()


def _plain(text) -> str:
    return " ".join((text or "").lower().replace("\u200b", "").split())


def _browser():
    """Handle of the window the tabs are in, brought to the front first: the app named, else the browser. False when it will not come."""
    match = pc._is_named(pc.aim()) if pc.aim() else winfocus.is_browser
    real = sys.platform == "win32" and not config.UNDER_TEST
    if real:
        winfocus.focus(match)
    if (real or pc.aim()) and not match(sight.foreground_title()):
        return False
    return winfocus.front()


def read_tabs() -> list:
    """Tab names of that window, left to right (asked again after every change)."""
    window = _browser()
    return [] if window is False else uia.tabs(window) or []


def matches(tabs, wanted: str):
    """The tabs that fit `wanted`, taking only the best kind of fit: the exact title, else starting with it, else containing it."""
    w = _plain(wanted)
    w = re.sub(r"\s+tab$", "", w)
    for fits in (lambda t: t == w, lambda t: t.startswith(w), lambda t: w in t):
        hit = [e for e in tabs if w and fits(_plain(_name(e)))]
        if hit:
            return hit
    return []


def _sound(word: str) -> str:
    """A rough key of how a word sounds: letters that are easily misheard for each other share a code."""
    w = re.sub(r"[^a-z0-9]", "", word.lower()).replace("ph", "f").replace("ck", "k")
    w = re.sub(r"le$", "l", w)
    code = {c: n for n, group in enumerate(("bdg", "pkqct", "fv", "szx", "mn", "l", "r", "j"), 1) for c in group}
    out = "".join(str(code.get(c, "a" if c in "aeiouy" else "" if c in "hw" else c)) for c in w)
    return re.sub(r"(.)\1+", r"\1", out)


def _closeness(said: str, words: str):
    """(clear, maybe) of a heard name against some words of a tab title, as scores from 0 to 1 (0 = not at all)."""
    said, words = re.sub(r"[^a-z0-9]", "", said.lower()), re.sub(r"[^a-z0-9]", "", words.lower())
    if not said or not words:
        return 0.0, 0.0
    spelled = difflib.SequenceMatcher(None, said, words).ratio()
    a, b = _sound(said), _sound(words)
    sounded = difflib.SequenceMatcher(None, a, b).ratio()
    same_sound = a == b and len(a) >= 3 and spelled >= 0.4
    # WHY: a longer name that sounds almost the same ("half a song" for "Hafiz song") is the same words misheard
    near_sound = min(len(a), len(b)) >= 5 and sounded >= 0.9 and spelled >= 0.6
    clear = max(spelled if spelled >= 0.8 else 0.0, 0.9 if same_sound or near_sound else 0.0)
    return clear, max(clear, spelled if spelled >= 0.65 else 0.0, sounded * 0.8 if sounded >= 0.75 and spelled >= 0.4 else 0.0)


def closest(tabs, wanted: str):
    """(the one tab title clearly meant by a misheard name, or None; the titles that are only possible)."""
    size = len(wanted.split()) or 1
    scores = {}
    for title in dict.fromkeys(_name(e) for e in tabs):
        words, last = title.split(), re.split(r"\s[-\u2013\u2014|]\s", title)[-1].split()
        # misheard words do not split the same way ("half a song" is two words), so one word more or less is tried too
        sizes = (size,) if size == 1 else (size - 1, size, size + 1)
        grams = [" ".join(words[i:i + n]) for n in sizes for i in range(max(1, len(words) - n + 1))]
        # the site's name is at the start of a title or after its last dash: only there can a match be a clear one
        ends = {" ".join(part[:n]) for part in (words, last) for n in sizes}
        clear = max(_closeness(wanted, g)[0] for g in ends)
        maybe = max(_closeness(wanted, g)[1] for g in [*grams, *ends])
        if maybe:
            scores[title] = (clear, maybe)
    ranked = sorted(scores, key=lambda t: scores[t][::-1], reverse=True)
    if ranked and scores[ranked[0]][0] and all(scores[ranked[0]][0] - scores[t][1] >= 0.15 for t in ranked[1:]):
        return ranked[0], []
    return None, ranked[:3]


def nearest(tabs, wanted: str) -> str:
    """The tab title that sounds most like `wanted`, however far off: it is only ever named in a question."""
    said = re.sub(r"[^a-z0-9]", "", wanted.lower())

    def score(title):
        words, size = title.split(), len(wanted.split()) or 1
        grams = [re.sub(r"[^a-z0-9]", "", " ".join(words[i:i + size]).lower()) for i in range(max(1, len(words) - size + 1))]
        return max(difflib.SequenceMatcher(None, _sound(said), _sound(g)).ratio() + difflib.SequenceMatcher(None, said, g).ratio()
                   for g in grams)
    return max(dict.fromkeys(_name(e) for e in tabs), key=score, default="")


def _not_found(wanted: str, tabs, maybe=()) -> str:
    """Name the closest tab and ask. No web search for something that was meant to be an open tab."""
    named = " or ".join(t[:60] for t in maybe) or nearest(tabs, wanted)[:60]
    if not named:
        return res.failed(f"I could not find a tab called {wanted}.", "not_found", "the tab list")
    question = f"I could not find a tab called {wanted}. The closest is {named}. Do you mean that one?"
    return res.asked(question + " Ask the user this.", say=question)


def _in_front(name: str) -> bool:
    """The page in front is this tab: its title starts with the tab's name (the browser's own name does not count)."""
    title = chesspage.without_board(sight.foreground_title()).lstrip("*")  # Notepad stars a tab that is not saved
    return bool(name) and _plain(pc.page_title(title)).startswith(_plain(name).lstrip("*")[:40])


def _select(index: int, name: str) -> bool:
    window = _browser()
    if window is False or not uia.select_tab(window, index):
        return False
    end = time.monotonic() + 1.0
    while not _in_front(name) and time.monotonic() < end:  # the title follows a moment later
        time.sleep(0.05)
    return _in_front(name)


def switch_to(name: str) -> bool:
    """Bring the tab called `name` to the front. True only when the window title says so."""
    if _in_front(name):
        return True
    index = next((i for i, t in enumerate(read_tabs()) if _name(t) == name), None)
    return index is not None and _select(index, name)


def _notepad_tab(wanted: str):
    """The newest Notepad tab of ours that `wanted` means, else None."""
    w = re.sub(r"\s+tab$", "", _plain(wanted))
    for tab in reversed(pc.made_tabs):
        name = _plain(tab[1])
        if w == name or w in ("untitled", "notepad", "the notepad") or (len(w) >= 4 and name.startswith(w)):
            return tab
    return None


def _close_notepad_tab(tab) -> str:
    handle, name = tab

    def bring():
        if not winfocus.raise_window(handle):
            return None
        names = uia.tabs(handle) or []
        at = next((i for i, t in enumerate(names) if _plain(t).lstrip("*").startswith(_plain(name)[:40])), None)
        return len(names) if at is not None and uia.select_tab(handle, at) else None

    count = bring()
    if count is None:
        return res.failed(f"I could not find my Notepad tab {name[:40]}, so I closed nothing.", "not_found", "Notepad's tab list")
    if sight.foreground_title().startswith("*"):  # a star: its text is not saved
        if (refused := permission(f"Close the Notepad tab {name[:40]}? Its text is not saved.")) is not None:
            return refused
        count = bring()
        if count is None:
            return res.failed("The Notepad tab moved while I asked, so I closed nothing.", "not_found", "Notepad's tab list")
    if pc._blocked(result := pc._call("Shortcut", {"shortcut": "ctrl+w"})):
        return result
    end = time.monotonic() + 1.0
    while len(uia.tabs(handle) or []) >= count:
        if time.monotonic() > end:
            return res.failed("Notepad kept the tab open, probably to ask whether to save it. Say save or don't save.",
                              "still_open", "Notepad's tab list")
        time.sleep(0.05)
    pc.made_tabs.remove(tab)
    return res.ok(f"Closed the Notepad tab {name[:40]}.", "Notepad has one tab fewer")


def close(wanted, front_title: str = "", tabs=None) -> str:
    """Close one tab for each name in `wanted`. Asks once for all the doubtful ones together."""
    if overlay.show_me_on():
        return res.refused("Show-me mode is on, so I closed nothing. Tell the user to click the x on each tab, or press ctrl+w.", "show_me")
    mine = [(n, t) for n in wanted if (not pc.aim() or "notepad" in pc.aim().lower()) and (t := _notepad_tab(n))]
    if mine:
        results = [_close_notepad_tab(t) for _, t in mine]
        others = [n for n in wanted if n not in [m for m, _ in mine]]
        if others:
            results.append(close(others, front_title, tabs))
        if len(results) == 1:
            return results[0]
        report = " ".join(str(r) for r in results)
        if all(r.status == res.OK for r in results):
            return res.ok(report, "each tab was checked")
        return res.partial(report, "some_tabs_left", "the tab lists", say=report)
    tabs = read_tabs() if tabs is None else tabs
    if not tabs:
        if front_title:
            return res.failed(f'The tab in front is "{front_title}", not "{wanted[0]}". I did not close anything.', "not_found")
        return res.failed("Closed 0 tabs: I could not read the browser's tab list. Is the browser open?", "no_tab_list")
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
    meant, unclear = [], []
    for name in list(missing):  # a misheard name ("Bugle"): only the one tab that is clearly it
        title, maybe = closest([e for e in tabs if _name(e) not in targets], name)
        if title:
            targets.append(title)
            missing.remove(name)
            meant.append(f"I heard {name} and took it to mean {title[:40]}.")
        elif maybe:
            unclear.append(f"Did you mean {' or '.join(t[:40] for t in maybe)} by {name}?")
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
            return res.partial(f"Closed {closed} tabs, then stopped. {stopped}", "stopped") if closed else stopped
        if not switch_to(title):
            stuck.append(title[:40])
            continue
        if sight.foreground_title().startswith("*"):  # Notepad: its text is not saved
            if (refused := permission(f"Close {title[:40]}? Its text is not saved.")) is not None:
                return refused
        if pc._blocked(pc._call("Shortcut", {"shortcut": "ctrl+w"})):
            stuck.append(title[:40])
            continue
        closed += 1
        if title == original:
            original = ""
        pc.wait_for_change(pc._pic_now, 0.3)
    if original:
        switch_to(original)
    left = read_tabs() if closed else []
    kept = closed - max(0, len(tabs) - len(left)) if left else 0  # close keys sent that took no tab away
    closed -= max(0, kept)
    report = f"Closed {closed} tab{'' if closed == 1 else 's'}."
    if kept > 0:
        report += f" {kept} of them {'is' if kept == 1 else 'are'} still open."
    if meant:
        report += " " + " ".join(meant)
    if missing:
        report += " I could not find " + " or ".join(missing) + "."
        closest_left = nearest([e for e in tabs if _name(e) not in targets], missing[0])
        ask = f"The closest is {closest_left[:60]}. Do you mean that one?" if closest_left else "Which tab did you mean?"
        unclear = unclear or [ask]
        report += " " + " ".join(unclear)
    if stuck:
        report += " I could not switch to " + ", ".join(stuck) + ", so I left it open."
    if not missing and not stuck and kept <= 0:
        return res.ok(report, "each tab was in front when its close key was sent")
    if closed:
        return res.partial(report, "some_tabs_left", "the tab list", say=report)
    if unclear:
        return res.asked(report, say=" ".join(unclear))
    return res.failed(report, "not_found", "the tab list", say=report)


_NUMBERS = {w: n for n, w in enumerate("one two three four five six seven eight nine ten".split(), 1)}


def _count(names) -> int:
    for word in " ".join(names).lower().split():
        if word.isdigit():
            return int(word)
        if word in _NUMBERS:
            return _NUMBERS[word]
    return 0


_ORDINALS = {w: n for n, w in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth".split(), 1)}
_POSITION = re.compile(r"^(?:the )?(?:tab (?:number )?)?(?P<which>second[ -](?:to[ -])?last|next[ -]to[ -]last|last|\d{1,2}(?:st|nd|rd|th)?|"
                       + "|".join(_ORDINALS) + r")(?: (?P<many>\d|two|three|four|five))?(?: (?:tab|one)s?)?$")


def positions(name: str, count: int) -> list:
    """Where in the row (0 = the left end) a name like "first", "3" or "last two tabs" points; [] when it is not a place."""
    found = _POSITION.match(_plain(name))
    if not found:
        return []
    which, many = found["which"], found["many"]
    n = int(many) if many and many.isdigit() else _NUMBERS.get(many, 1)
    if which == "last":
        return list(range(max(0, count - n), count))
    if which.endswith("last"):
        return [count - 2] if count > 1 else []
    at = _ORDINALS.get(which) or int(re.match(r"\d+", which)[0])
    if many:  # "first two"
        return list(range(min(n, count))) if at == 1 else []
    return [at - 1] if 1 <= at <= count else []


def _close_at(tabs, places) -> str:
    """Close the tabs at these places, from the right so the others do not move, and count them in the tab list after."""
    titles = [_name(tabs[i]) for i in places]
    unsaved = [t for t in titles if pc._unsaved_risk(t)]  # closing a saved tab is not on the ASK FIRST list
    if unsaved and (refused := permission(f"These may have text you have not saved: {', '.join(t[:30] for t in unsaved)}. Close {len(places)} tabs?")) is not None:
        return refused
    sent = 0
    for at in sorted(places, reverse=True):
        if stopflag.refusal() is not None:
            break
        now = read_tabs()
        title = _name(tabs[at])
        if at < len(now) and _name(now[at]) == title and _select(at, title) and not pc._blocked(pc._call("Shortcut", {"shortcut": "ctrl+w"})):
            sent += 1
            pc.wait_for_change(pc._pic_now, 0.3)
    return _closed_report(tabs, sent, len(places))


def _closed_report(before, sent: int, wanted: int) -> str:
    """"Closed N tabs" counts what is gone from the tab list, not the close keys that were sent."""
    left = read_tabs()
    closed = min(sent, max(0, len(before) - len(left))) if left else sent  # no list at all: the window went with its last tab
    report = f"Closed {closed} tab{'' if closed == 1 else 's'}."
    if closed == wanted:
        return res.ok(report, "the tab list got shorter")
    report += f" {wanted - closed} of them {'is' if wanted - closed == 1 else 'are'} still open."
    return (res.partial if closed else res.failed)(report, "some_tabs_left", "the tab list", say=report)


def pc_tabs(action: str, names: list[str] = None) -> str:
    """Work with browser tabs by name, also tabs that are not in front. Give EVERY tab name in ONE call.

    Args:
        action: 'close' (the named tabs), 'switch' (go to the first named tab), 'close_right' (close every tab to the right of the one in front), 'close_last' (close the last N tabs at the end of the row: names=['3']), 'close_duplicates', or 'reopen' (the last closed tab).
        names: Words from the tab titles, for example ['Speedtest', 'GitHub'], or places in the row: ['first'], ['second'], ['3'], ['last'], ['last two'].
    """
    action, names = (action or "").strip().lower(), [n for n in as_list(names) if n.strip()]
    if (stopped := stopflag.refusal()) is not None:
        return stopped
    if overlay.show_me_on():
        return res.refused("Show-me mode is on, so I touched no tab. Tell the user what to click.", "show_me")
    if action == "reopen":
        if _browser() is False:
            return res.failed(f"I could not bring {pc.aim() or 'a browser'} to the front, so I did not press anything.", "no_browser")
        result = pc._call("Shortcut", {"shortcut": "ctrl+shift+t"})
        return result if pc._blocked(result) else res.ok("Reopened the last closed tab.", "the reopen key was sent")
    if action in ("close", "switch") and not names:
        return res.asked("Tell me which tabs, for example 'Gmail'.")
    tabs = read_tabs() if action != "close" or any(positions(n, 99) for n in names) else None
    if action == "close":
        if tabs:
            places = [positions(n, len(tabs)) for n in names]
            if all(places):
                return _close_at(tabs, sorted({i for p in places for i in p}))
        return close(names, tabs=tabs)
    if action == "switch":
        # a title that says it wins over a place: a tab really called "First" is still found by name
        if tabs and (not matches(tabs, names[0]) or names[0].strip().isdigit()) and (at := positions(names[0], len(tabs))):
            title = _name(tabs[at[0]])
            if _select(at[0], title):
                return res.ok(f"Switched to tab {at[0] + 1} of {len(tabs)}: {title}.", "the window title", say=f"Switched to {title[:60]}.")
            return res.failed(f"I could not switch to tab {at[0] + 1}.", "not_switched", "the window title")
        hit, heard_as = matches(tabs, names[0]), ""
        if not hit:
            title, maybe = closest(tabs, names[0])
            if not title:
                return _not_found(names[0], tabs, maybe)
            hit, heard_as = [title], f"I heard {names[0]} and took it to mean {title[:40]}. "
        if switch_to(_name(hit[0])):
            return res.ok(f"{heard_as}Switched to {_name(hit[0])}.", "the window title", say=f"Switched to {_name(hit[0])[:60]}.")
        return res.failed(f"I could not switch to {names[0]}.", "not_switched", "the window title")
    if action in ("close_right", "close_duplicates", "close_last"):
        if not tabs:
            return res.failed("Closed 0 tabs: I could not read the browser's tab list.", "no_tab_list")
        if action == "close_right":
            here = next((i for i, e in enumerate(tabs) if _in_front(_name(e))), None)
            if here is None:
                return res.failed("Closed 0 tabs: I could not tell which tab is in front.", "no_front_tab")
            extra = [_name(e) for e in tabs[here + 1:]]
        elif action == "close_last":
            count = _count(names)
            if not count:
                return res.asked("How many tabs from the end should I close?")
            return _close_at(tabs, list(range(max(0, len(tabs) - count), len(tabs))))
        else:
            # only the tabs you named. A site's name beside another name ("Beta Squad", "YouTube") does not widen it.
            wanted = [n for n in names if _plain(n) not in ("youtube", "google", "github", "chrome")] or names
            meant = [e for n in wanted for e in matches(tabs, n)] if names else tabs
            seen, extra = set(), []
            for e in [e for e in tabs if e in meant]:
                extra += [_name(e)] if _name(e) in seen else []
                seen.add(_name(e))
        if not extra:
            return res.ok("Closed 0 tabs: there was nothing to close.", "the tab list", say="There was nothing to close.")
        unsaved = [t for t in extra if pc._unsaved_risk(t)]  # closing a saved tab is not on the ASK FIRST list
        if unsaved and (refused := permission(f"These may have text you have not saved: {', '.join(t[:30] for t in unsaved)}. Close {len(extra)} tabs?")) is not None:
            return refused
        closed = 0
        for title in extra:
            same = [i for i, t in enumerate(read_tabs()) if _name(t) == title]
            if not same or stopflag.refusal() is not None:
                continue
            # the right-most one: for duplicates the first stays
            if _select(same[-1], title) and not pc._blocked(pc._call("Shortcut", {"shortcut": "ctrl+w"})):
                closed += 1
                pc.wait_for_change(pc._pic_now, 0.3)
        return _closed_report(tabs, closed, len(extra))
    return res.failed("Say close, switch, close_right, close_last, close_duplicates or reopen.", "bad_arguments")
