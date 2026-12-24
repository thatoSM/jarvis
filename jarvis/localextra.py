"""More things done on the PC with no model: shortcuts, searches, folders, timers, notes, facts, history and clicking by name.

Only whole, clear phrases match. Keys sent here change no text and delete nothing; anything risky goes through the yes/no."""
import re
import subprocess
import sys
import time
from urllib.parse import quote_plus

from . import result as res
from . import actionlog, myrules, config, confirm, facts, health, memory, mistakes, offline, offlinepc, overlay, sight, windowcmd, winfocus
from .tools import apps, memory_tools, notes, pc, studystash, timers
from .winproc import NO_WINDOW

KEYS = {"ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "tab": 0x09, "t": 0x54, "w": 0x57, "f5": 0x74, "left": 0x25,
        "up": 0x26, "right": 0x27, "down": 0x28, "d": 0x44, "plus": 0xBB, "minus": 0xBD}
SHORTCUTS = {
    r"(open )?(a )?new tab": ("ctrl+t", "New tab."),
    r"reopen (the )?(closed |last )?tab": ("ctrl+shift+t", "Reopened."),
    r"next tab": ("ctrl+tab", "Next tab."),
    r"previous tab|last tab": ("ctrl+shift+tab", "Previous tab."),
    r"go back": ("alt+left", "Back."),
    r"go forward": ("alt+right", "Forward."),
    r"(refresh|reload)( (the )?page)?": ("f5", "Refreshed."),
    r"show (the )?desktop|minimi[sz]e (all|everything)": ("win+d", "Desktop."),
    r"zoom in": ("ctrl+plus", "Zoomed in."),
    r"zoom out": ("ctrl+minus", "Zoomed out."),
}
FOLDERS = {"downloads": "Downloads", "documents": "Personal", "desktop": "Desktop", "pictures": "My Pictures", "music": "My Music", "videos": "My Video"}


def send_keys(combo):
    """Press a shortcut with Windows itself (no helper to start). A no-op elsewhere; tests replace it."""
    if sys.platform != "win32":
        return
    if myrules.never_input(sight.foreground_title()):
        return
    import ctypes
    codes = [KEYS[k] for k in combo.split("+")]
    for code in codes:
        ctypes.windll.user32.keybd_event(code, 0, 0, 0)
    for code in reversed(codes):
        ctypes.windll.user32.keybd_event(code, 0, 2, 0)


def _blocked():
    """Why keys must not be sent right now, or None."""
    if overlay.show_me_on():
        return "Show-me mode is on, so I pressed nothing. Say stop show me and ask again."
    if health.screen_locked():
        return f"Nothing was done: {health.LOCKED}."
    if health.window_is_elevated():
        return f"Nothing was done: {health.ELEVATED}."
    if words := myrules.never_input(sight.foreground_title()):
        return words
    why = sight.is_sensitive(sight.foreground_title())
    return f"Nothing was done: {why}." if why else None


TAB_KEYS = ("ctrl+t", "ctrl+tab", "ctrl+shift+tab", "ctrl+shift+t")


def _press(combo, said):
    # WHY: Notepad has tabs too; with it in front, "open a new tab" means a Notepad tab, not the browser
    notepad = sight.foreground_title().endswith("- Notepad")
    if combo in TAB_KEYS and not notepad and not winfocus.focus(winfocus.is_browser):
        return "I could not bring a browser to the front, so I did not press anything."
    if problem := _blocked():
        return problem
    send_keys(combo)
    actionlog.record(f"pressed {combo}", cannot="I cannot undo a key press; use your own keyboard if something looks wrong.")
    return said


def _close_tab():
    title = sight.foreground_title()
    if not winfocus.is_browser(title):
        return "The window in front is not a browser, so I did not close anything."
    if re.search(r"draft|compose|unsaved|editing|\*", title, re.I) and not confirm.ask(f"Close the tab {title[:60]}? It may hold unsaved text."):
        return "Okay, I left it open."
    if problem := _blocked():
        return problem
    send_keys("ctrl+w")
    actionlog.record("closed a browser tab", undo=lambda: _press("ctrl+shift+t", ""))
    return "Closed the tab."


def _folder(name):
    if sys.platform == "win32":
        shell = {"downloads": "shell:Downloads", "documents": "shell:Personal", "desktop": "shell:Desktop",
                 "pictures": "shell:My Pictures", "music": "shell:My Music", "videos": "shell:My Video"}[name]
        subprocess.Popen(["explorer.exe", shell], creationflags=NO_WINDOW)
    actionlog.record(f"opened the {name} folder", cannot="Close the folder window if you do not want it.")
    return f"Opened {name}."


def _web(url):
    if offline.is_offline() or config.FORCE_OFFLINE:
        return "I'm offline, so I can't search the web or open sites."
    done = apps.open_website(url)
    rest = done.split(" Wait a moment")[0]
    return done.with_text(rest) if isinstance(done, res.Result) else rest  # the rest of that sentence is for the model, not for your ears


def _facts():
    return [(k, v) for k, v in memory.all_facts() if not config.is_name_key(k)]


def _list_facts():
    facts = _facts()
    if not facts:
        return "I have not saved any facts about you."
    return "I know: " + "; ".join(f"{i}, {k} is {v}" for i, (k, v) in enumerate(facts, 1)) + ". Say forget fact 1, or change fact 1 to something."


def _fact_key(which):
    facts = _facts()
    which = which.strip().lower().removeprefix("my ").removeprefix("number ")
    if which.isdigit():
        return facts[int(which) - 1][0] if 0 < int(which) <= len(facts) else None
    return next((k for k, _v in facts if k == which), None)


def _forget(which):
    key = _fact_key(which)
    if key is None:
        return "I have no fact like that. Ask what do you know about me."
    return memory_tools.forget_fact(key)  # asks yes/no itself and reads the fact back


def _change(which, value):
    key = _fact_key(which)
    if key is None:
        return "I have no fact like that. Ask what do you know about me."
    old = dict(_facts())[key]
    if not confirm.ask(f"Change {key} from {old} to {value}?"):
        return "Okay, I left it."
    memory_tools.remember_fact(key, value)
    actionlog.record(f"changed the fact {key}", undo=lambda: memory_tools.remember_fact(key, old))
    return f"Changed: {key} is {value}."


def _add_note(text, subject="general"):
    before = {r[0] for r in memory.db().execute("SELECT id FROM notes")}
    notes.add_note(subject, text)
    new = [r[0] for r in memory.db().execute("SELECT id FROM notes") if r[0] not in before]

    def undo():
        with memory.db():
            memory.db().executemany("DELETE FROM notes WHERE id = ?", [(i,) for i in new])
    actionlog.record(f"saved a note: {text[:40]}", undo=undo)
    return "Note saved."


def _media(key):
    from . import control
    if overlay.show_me_on():
        return "Show-me mode is on, so I pressed nothing. Say stop show me and ask again."
    return control.media(key)


_NOTEPAD = re.compile(r"^\W*(?:(?:hey )?jarvis\W+)?(?:(?:please|can you|could you)\s+)?(?:type|write) (.+?) (?:in|into)(?: the| my)? note ?pad\W*$", re.I)


def _notepad_text(t, original):
    """The words of "type X in Notepad", with their capitals. None when it is not that, or no Notepad is open (then the model
    can open one first)."""
    if not re.fullmatch(r"(?:type|write) .+ (?:in|into)(?: the| my)? note ?pad", t):
        return None
    m = _NOTEPAD.match(original or "")
    if not m or not any(pc._is_notepad(title) for _h, title in winfocus.windows()):
        return None
    return m.group(1).strip().strip('"\u201c\u201d')


def run(t, original=""):
    todo = job(t, original)
    return todo() if todo else None


def job(t, original="", strict=False):
    """What would be done for t (the cleaned, lower-case command; original keeps capitals and punctuation), as a function not
    yet called. None = not one of ours."""
    for pattern, (combo, said) in SHORTCUTS.items():
        if re.fullmatch(pattern, t):
            return lambda combo=combo, said=said: _press(combo, said)
    if re.fullmatch(r"close (this |the )?tab", t):
        return _close_tab
    if m := re.fullmatch(r"(?:search|look) (?:on )?youtube for (.+)|(?:play|search for) (.+) on youtube", t):
        return lambda: _web("https://www.youtube.com/results?search_query=" + quote_plus(m.group(1) or m.group(2)))
    if m := re.fullmatch(r"(?:search|find|look in) my notes (?:for |about )?(.+)", t):
        return lambda: notes.search_notes(m.group(1))
    if m := re.fullmatch(r"search (?:studystash|study stash) (?:for )?(.+)", t):
        return lambda: studystash.search_studystash(m.group(1))
    if m := re.fullmatch(r"(?:search|look)(?: for)? (.+?) (?:on|in|from) (?:the |my )?(?:windows )?(?:task ?bar|start menu|windows search|search bar)(.*)", t):
        if re.fullmatch(r" (?:and )?(?:then )?(?:open|start|launch) (?:it|that)(?: up)?", m.group(2)):
            return lambda: apps.windows_search(m.group(1))
        return None  # anything more than that goes to the model
    if m := re.fullmatch(r"(?:google|search (?:google |the web |online )?for) (.+)", t):
        return lambda: _web("https://www.google.com/search?q=" + quote_plus(m.group(1)))
    if m := re.fullmatch(r"(?:open|show)(?: me)? (?:my |the )?(downloads|documents|desktop|pictures|music|videos)(?: folder)?", t):
        return lambda: _folder(m.group(1))
    if re.fullmatch(r"(what('s| is) (the |today's )?date( today)?|what day is it( today)?|today's date)", t):
        return lambda: "It is " + time.strftime("%A %d %B %Y").replace(" 0", " ") + "."
    if typed := _notepad_text(t, original):
        return lambda: pc.pc_type_window("Notepad", typed)
    if found := windowcmd.job(t):
        return found
    if m := re.fullmatch(r"(play|pause|resume|next|previous|skip)(?: (?:the |this )?(?:music|song|video|track))?", t):
        return lambda: _media({"next": "next", "skip": "next", "previous": "previous"}.get(m.group(1), "play"))
    if re.fullmatch(r"(list|show)( me)?( my| the)? timers|what timers (are|do i have)( running)?", t):
        return lambda: timers.list_timers()
    if m := re.fullmatch(r"(?:set|start) (?:a |an )?(\d+)[ -](second|minute|hour) timer", t):
        amount, unit = float(m.group(1)), m.group(2)
        return lambda: timers.set_timer(**({"seconds": amount} if unit == "second" else {"minutes": amount * (60 if unit == "hour" else 1)}))
    if m := re.fullmatch(r"(?:cancel|stop|delete) (?:the |my )?(?:(\w+) )?timer", t):
        return lambda: timers.cancel_timer(m.group(1) or "")
    if m := re.match(r"^\s*(?:hey )?(?:jarvis[, ]+)?(?:take|add|make) a note (?:under|in|for) ([\w ]{2,30}?)\s*[:,]\s*(.+?)[\s.]*$", original, re.I):
        return lambda: _add_note(m.group(2), m.group(1))
    if m := re.match(r"^\s*(?:hey )?(?:jarvis[, ]+)?(?:(?:please|can you|could you) )?(?:jot|write|note) down (?:under|in|for) ([\w ]{2,30}?) that (.+?)[\s.?]*$", original, re.I):
        return lambda: _add_note(m.group(2), m.group(1))
    if m := re.fullmatch(r"wake me(?: up)? in (a quarter of an hour|half an hour|an hour|\d+ (?:minute|hour)s?)", t):
        words = m.group(1)
        minutes = {"a quarter of an hour": 15, "half an hour": 30, "an hour": 60}.get(words) or int(words.split()[0]) * (60 if "hour" in words else 1)
        return lambda: timers.set_timer(minutes=minutes, label="wake up")
    if m := re.match(r"^\s*(?:hey )?(?:jarvis[, ]+)?(?:please )?remember that my ([\w ]{2,40}?) is (.+?)[\s.]*$", original, re.I):
        return lambda: memory_tools.remember_fact(m.group(1).lower(), m.group(2))
    if m := re.fullmatch(r"what(?:'s| is) my ([\w ]+)", t):
        if value := dict(_facts()).get(m.group(1)):  # only a fact you saved; anything else goes to the model
            return lambda: f"Your {m.group(1)} is {value}."
    if re.fullmatch(r"(?:how (?:long|much time)(?: is)? (?:left|remaining) on|check)(?: my| the)?(?: \w+)? timers?", t):
        return lambda: timers.list_timers()
    if m := re.fullmatch(r"(?:open|go to|visit)(?: the)?(?: website| site)? ([a-z0-9]+) (?:dot )?(com|org|net|co za)", t):
        return lambda: _web(f"https://www.{m.group(1)}.{m.group(2).replace(' ', '.')}")
    if re.fullmatch(r"what (?:can you (?:still )?do|works|still works)(?: when (?:i am|i'm|you are|you're))? offline", t):
        return lambda: offline.CAPABILITIES
    if (total := facts.arithmetic(original or t)) is not None:
        return lambda: total
    if m := re.match(r"^\s*(?:jarvis[, ]+)?(?:take a note|add a note|note that|make a note)[\s:,]+(.+?)[\s.]*$", original, re.I):
        return lambda: _add_note(m.group(1))
    if re.fullmatch(r"what (do you know|have you saved|do you remember) about me", t):
        return lambda: _list_facts()
    if m := re.fullmatch(r"forget (?:fact )?(?:number )?(\d+|my [\w ]+)", t):
        return lambda: _forget(m.group(1))
    if m := re.fullmatch(r"(?:change|correct|update) (?:fact )?(?:number )?(\d+|my [\w ]+?) to (.+)", t):
        return lambda: _change(m.group(1), m.group(2))
    if re.fullmatch(r"what (did you|have you) (just )?(do|done)|what did you do", t):
        return lambda: actionlog.recent()
    if re.fullmatch(r"undo( that| the last (thing|action))?", t):
        return lambda: actionlog.undo()
    if re.fullmatch(r"that (was|is) wrong", t):
        return lambda: mistakes.wrong()
    if m := re.fullmatch(r"fix that(?:,)?(?: it should be| i meant| i said)?(.*)", t):
        return lambda: mistakes.fix(m.group(1).strip())
    if re.fullmatch(r"delete (my |the )?logs", t):
        return lambda: mistakes.delete_all() if confirm.ask("Delete the mistake log, saved test cases and action history?") else "Okay, I kept them."
    # WHY not when strict: "click X" by name may find nothing and pass the words on, so it is never a full match for Live
    if (offline.is_offline() or config.FORCE_OFFLINE) and facts.needs_live_news(t):
        return lambda: facts.NO_LIVE_NEWS
    return None if strict else offlinepc.job(t)
