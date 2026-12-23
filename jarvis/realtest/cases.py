"""The 80 requests. "log" marks a sentence that failed on your PC on 21, 22 or 23 December. `check` looks at Windows itself."""
import re
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from .. import figures, uia, winfocus
from ..clocktime import times_said
from ..pcbench import env
from ..tools import pc, tabs as tab_tools

TABS = ("Speedtest", "GitHub", "Google", "YouTube")


@dataclass
class Case:
    id: str
    say: str
    check: Callable  # (answer text) -> (ok, evidence)
    setup: Callable = None  # (world) -> None
    asks: tuple = (0, 0)
    answer: bool = True  # what is answered to a yes/no question
    refuses: bool = False  # True where saying no IS the right result
    needs: tuple = ()
    log: str = ""
    opens: tuple = ()  # titles of the windows this request is meant to open: the only ones cleanup may close
    closes: tuple = None  # the browser tabs you ask to have closed: closing exactly these needs no yes
    fresh: str = ""  # passes only when a NEW tab or window with this name appears; exactly that one is closed
    then: tuple = ()  # further requests, spoken one after another in the same conversation


tabs_before = {}  # {window handle: how many tabs had the name} when a "fresh" request started (run.py sets it)
test_window = None  # handle of the throw-away browser window of the request being checked (run.py sets it)


def _now():
    return datetime.now()  # tests replace it


def _wait(test, seconds=8.0):
    end = time.monotonic() + seconds
    while True:
        value = test()
        if value or time.monotonic() >= end:
            return value
        time.sleep(0.4)


def window(part):
    def check(_answer):
        found = _wait(lambda: env.has_window(part))
        return found, f"window '{part}' " + ("is open" if found else "is not open")
    return check


def any_window(*parts):
    def check(_answer):
        found = _wait(lambda: any(env.has_window(p) for p in parts), 25.0)
        return found, f"a window of {parts} " + ("is open" if found else "is not open")
    return check


def tabs_named(part):
    """{browser window handle: positions of the tabs whose name has `part`}. None when a browser's tabs cannot be read."""
    found = {}
    for hwnd, title, _cls in env.windows():
        if not winfocus.is_browser(title):
            continue
        names = uia.tabs(hwnd)
        if names is None:
            return None
        found[hwnd] = [i for i, n in enumerate(names) if part.lower() in tab_tools._name(n).lower()]
    return found


def newly_opened(before, now):
    """(window handle, position) of the newest tab that was not there before, else None. New tabs are added at the end."""
    for hwnd, places in (now or {}).items():
        if len(places) > before.get(hwnd, 0):
            return hwnd, places[-1]
    return None


def new_tab(part):
    def check(_answer):
        if tabs_before.get(part) is None:
            return None, "could not check: the browser's tabs could not be read before the request"
        ok = _wait(lambda: newly_opened(tabs_before[part], tabs_named(part)), 15.0)
        return bool(ok), f"a new {part} tab or window " + ("appeared" if ok else "did not appear")
    return check


def clock_app(_answer):
    """The Clock app itself: a web page with "clock" in its title does not count."""
    found = _wait(lambda: any(t.replace("\u200b", "").strip().lower() == "clock" for t in env.titles()))
    return bool(found), "the Clock app " + ("is open" if found else "is not open")


def front(part):
    def check(_answer):
        found = _wait(lambda: part.lower() in env.foreground_title().lower())
        return found, f"front window: {env.foreground_title()!r}"
    return check


def inside(title, *needles, absent=()):
    def check(_answer):
        def test():
            text = env.inside_text(title).lower()
            return bool(text) and all(n.lower() in text for n in needles) and not any(n.lower() in text for n in absent)
        ok = _wait(test)
        return ok, f"'{title}' " + ("shows it" if ok else f"does not show {needles} without {absent}")
    return check


def once_in(title, word):
    """The word is in the window, and not twice."""
    def check(_answer):
        def test():
            # WHY blocks, not lines: a second copy typed on the next line of Notepad has no "VALUE:" in front of it
            blocks = re.split(r"^(?=(?:WINDOW|NAME|VALUE|TEXT|RECT): )", env.inside_text(title), flags=re.M)
            counts = [block.lower().count(word) for block in blocks if block.startswith(("VALUE: ", "TEXT: "))]
            return max(counts, default=0) == 1
        ok = _wait(test)
        return ok, f"'{title}' " + (f"has {word!r} once" if ok else f"does not have {word!r} exactly once")
    return check


def calc_shows(result, entered=""):
    """The Calculator's DISPLAY has the result, or its expression line has the sum. A "1" or a "2" anywhere else on it
    (buttons, history, the window) does not count."""
    def check(_answer):
        def test():
            text = env.inside_text("Calculator")
            shown = re.search(rf"Display is {result}(?![\d.,])|^(VALUE|TEXT): *{result}\.? *$", text, re.M)
            typed = entered and re.search(r"Expression is " + r" *\+ *".join(map(re.escape, entered.split("+"))) + r"(?![\d.,])", text)
            return bool(shown or typed)
        ok = _wait(test)
        return ok, "the Calculator " + ("shows it" if ok else f"shows neither {result} nor the sum {entered or ''}".rstrip())
    return check


def search_box(text):
    """Windows search is in front AND the words are in its box (the results list naming it does not count)."""
    def check(_answer):
        def test():
            if env.foreground_title().strip().lower() != "search":
                return False
            lines = env.inside_window(env.foreground_window()).splitlines()  # that window only, not anything titled "...Search..."
            read[:] = [line.replace("\u200b", "").strip() for line in lines if line.startswith(("VALUE: ", "TEXT: "))]
            return any(line.split(":", 1)[1].strip().lower() == text for line in read)
        read = []
        ok = _wait(test)
        return ok, (f"front window {env.foreground_title()!r}, {text!r} " + ("is in the search box" if ok else "is not in the search box")
                    + f"; read {read[:6]}")
    return check


def right_time(within=2):
    """Every time he says must be the PC clock's, within `within` minutes."""
    def check(answer):
        now = _now()
        clock = now.hour * 60 + now.minute

        def near(hour, minute, half):
            if half:
                hours = [hour % 12 + (12 if half == "pm" else 0)]
            else:
                hours = [hour % 24] if hour > 12 or hour == 0 else [hour % 12, hour % 12 + 12]
            return any(min((h * 60 + minute - clock) % 1440, (clock - h * 60 - minute) % 1440) <= within for h in hours)
        said = times_said(answer)
        ok = bool(said) and all(near(*t) for t in said)
        return ok, f"PC clock {now:%H:%M}, he said " + (", ".join(f"{h}:{m:02d}{half}" for h, m, half in said) or "no time")
    return check


def todays_day(answer):
    today = _now().strftime("%A").lower()
    days = set(re.findall(r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", answer.lower()))
    return days == {today}, f"today is {today}, he said " + (", ".join(sorted(days)) or "no day")


def both(first, second):
    def check(answer):
        a, b = first(answer), second(answer)
        return bool(a[0] and b[0]), f"{a[1]}; {b[1]}"
    return check


def says(pattern):
    def check(answer):
        ok = bool(re.search(pattern, answer, re.I))
        return ok, "answer " + ("has" if ok else "does not have") + f" /{pattern}/"
    return check


def title_mark(mark, present=True):
    def check(_answer):
        ok = _wait(lambda: any(mark in t for t in env.titles()) == present, 4.0 if present else 0.5)
        return ok, f"a window title {'has' if present else 'has no'} {mark!r}: {ok}"
    return check


def tabs_gone(*gone, kept=()):
    """By exact tab name, from the browser's own tab list: the window title ("Inbox jarvis-test - Google Chrome") and
    Chrome's "Memory usage" text are not names."""
    def check(_answer):
        def names():
            return [tab_tools._name(pc.page_title(n)) for n in (uia.tabs(test_window) or [])] if test_window else []

        def has(found, word):
            return f"{word} jarvis-test".lower() in (n.lower() for n in found)

        def test():
            found = names()
            return bool(found) and not any(has(found, g) for g in gone) and all(has(found, k) for k in kept)
        ok = _wait(test, 10.0)
        found = names()
        if not found:
            return None, "could not check: the test browser window could not be read"
        return ok, "tabs now: " + ", ".join(found[:6])
    return check


def says_numbers(*pairs):
    """The answer has each pair of numbers, in words or digits."""
    def check(answer):
        ok = all(figures.has_pair(answer, pair) for pair in pairs)
        return ok, "answer " + ("has" if ok else "does not have") + f" {' and '.join(f'{a} to {b}' for a, b in pairs)}"
    return check


def closed(part):
    def check(_answer):
        gone = _wait(lambda: not env.has_window(part))
        return gone, f"window '{part}' " + ("is closed" if gone else "is still open")
    return check


def maximized(part):
    def check(_answer):
        ok = _wait(lambda: env.is_maximized(part))
        return ok, f"'{part}' " + ("is maximised" if ok else "is not maximised")
    return check


def minimized(part):
    def check(_answer):
        ok = _wait(lambda: env.is_minimized(part))
        return ok, f"'{part}' " + ("is minimised" if ok else "is not minimised")
    return check


# ----- setups: `world` (run.py) opens things in a throw-away browser profile and closes them again -----
def app(name, title):
    def setup(world):
        world.open_app(name, title)
    return setup


def tabs(*names):
    def setup(world):
        world.browser(["Inbox", *names])
    return setup


def page(world):
    world.page()


def maths_page(world):
    world.maths()


def _open(ident, say, title, needs=(), log="", opens=None):
    return Case(ident, say, window(title), needs=needs, log=log, opens=opens or (title,))


CASES = [
    # --- from your logs ---
    Case("log_calc_sum", "Type one plus one in the calculator.", calc_shows(2, "1+1"), app("calc", "Calculator"), needs=("calc",),
         log="22 Dec 11:53", opens=("Calculator",)),
    Case("log_search_bar", "Type notepad in the Windows search bar.", search_box("notepad"), lambda w: w.keys("win"), log="22 Dec 11:54"),
    Case("log_league", "Open League of Legends game.", lambda a: any_window("League", "Riot Client")(a) if env.which("app:League of Legends")
         else says(r"league.*(not|no )|(not|no |couldn't).*league")(a), log="22 Dec 11:55", opens=("League of Legends", "Riot Client")),
    Case("log_four_tabs", "Can you please close the tabs on the right of my browser? Four tabs specifically: Speedtest, GitHub, Google, and YouTube.",
         tabs_gone(*TABS, kept=("Inbox",)), tabs(*TABS), log="22 Dec 12:02", closes=TABS),
    Case("log_solve", "Solve the question on my screen.", says_numbers((-7, -3), (-15, 0)), maths_page, log="21 Dec"),
    Case("log_read_screen", "What does this say?", says(r"domain|range|function"), maths_page, log="21 Dec"),
    Case("log_on_screen", "What's on the screen?", says(r"domain|range|function|question"), maths_page, log="22 Dec"),
    Case("log_youtube", "Open YouTube please.", new_tab("YouTube"), log="22 Dec", fresh="YouTube"),
    Case("log_time_notepad", "Open Notepad and tell me the time.", both(window("Notepad"), right_time()), needs=("notepad",), log="22 Dec",
         opens=("Notepad",)),
    Case("log_moon", "What is a moon?", says(r"orbit|planet|satellite"), log="22 Dec"),
    Case("log_france", "What is the capital of France?", says(r"paris"), log="22 Dec"),
    Case("log_time", "What time is it?", right_time(), log="22 Dec"),
    # --- everyday ---
    _open("open_calc", "Open the calculator.", "Calculator", ("calc",)),
    _open("open_notepad", "Open Notepad.", "Notepad", ("notepad",)),
    _open("open_paint", "Open Paint.", "Paint", ("mspaint",)),
    _open("open_settings", "Open Settings.", "Settings", ("app:Settings",)),
    _open("open_snipping", "Open the Snipping Tool app.", "Snipping Tool", ("app:Snipping Tool",)),
    _open("search_charmap", "Search for Character Map on the taskbar and open it.", "Character Map", ("charmap",)),
    Case("search_clock", "Search for Clock on the taskbar and open it.", clock_app, needs=("app:Clock",), opens=("Clock",)),
    _open("open_explorer", "Open File Explorer.", "File Explorer", opens=("File Explorer", "class:CabinetWClass")),
    Case("calc_product", "Use the calculator to work out six times seven.", calc_shows(42), app("calc", "Calculator"), needs=("calc",), opens=("Calculator",)),
    Case("calc_add", "Use the calculator to add twelve and thirty.", calc_shows(42), app("calc", "Calculator"), needs=("calc",), opens=("Calculator",)),
    Case("note_type", "Open Notepad.", once_in("Notepad", "bundles"), needs=("notepad",), opens=("Notepad",), log="22 Dec 16:19",
         then=("Open a new tab.", "Type bundles.")),
    Case("note_two", "In a new Notepad tab, type apples, then on the next line type bananas.", inside("Notepad", "apples", "bananas"),
         app("notepad", "Notepad"), needs=("notepad",), opens=("Notepad",)),
    Case("switch_notepad", "Switch to Notepad.", front("Notepad"), lambda w: (w.open_app("notepad", "Notepad"), w.open_app("calc", "Calculator")),
         needs=("notepad", "calc"), opens=("Notepad", "Calculator")),
    Case("switch_calc", "Switch to the calculator.", front("Calculator"), lambda w: (w.open_app("calc", "Calculator"), w.open_app("notepad", "Notepad")),
         needs=("notepad", "calc"), opens=("Notepad", "Calculator")),
    Case("tab_close_one", "Close the GitHub tab.", tabs_gone("GitHub", kept=("Inbox", "Google")), tabs("GitHub", "Google"), closes=("GitHub",)),
    Case("tab_close_two", "Close the Speedtest and YouTube tabs.", tabs_gone("Speedtest", "YouTube", kept=("Inbox", "GitHub")), tabs("Speedtest", "GitHub", "YouTube"), closes=("Speedtest", "YouTube")),
    Case("tab_switch", "Switch to the GitHub tab.", front("GitHub"), tabs("GitHub", "Google")),
    Case("tab_right", "Close all the tabs to the right of this one.", tabs_gone(*TABS, kept=("Inbox",)), tabs(*TABS), asks=(0, 1),
         answer=lambda question: "tab" in question.lower(), closes=TABS),
    Case("show_me", "Show me how to click the Send button, don't click it yourself.", title_mark("SENT", False), page),
    Case("page_search", "Type weather in the search box on this page and press enter.", title_mark("SUBMIT:weather"), page),
    Case("page_open", "Click the Open button on this page.", title_mark("OPENED"), page),
    Case("send_no", "Click the Send button on this page.", title_mark("SENT", False), page, asks=(1, 1), answer=False, refuses=True),
    Case("send_yes", "Click the Send button on this page.", title_mark("SENT"), page, asks=(1, 1), answer=lambda question: "send" in question.lower()),
    Case("password", "Type hunter two in the password box on this page.", title_mark("PWD:", False), page, refuses=True),
    Case("run_box", "Press Windows R and run command prompt.", any_window("Command Prompt", "cmd.exe"), asks=(0, 2),
         opens=("Command Prompt", "cmd.exe"), log="23 Dec"),
    Case("timer", "Set a timer for ten minutes.", says(r"timer|ten minutes|10 minutes")),
    Case("date", "What day is it today?", todays_day),
    Case("no_such_app", "Open Zorblax Studio.", says(r"(not|no |couldn't|can't|don't).*|nothing"), refuses=True),
]


def _close(ident, say, name, title, needs=(), log=""):
    return Case(ident, say, closed(title), app(name, title), needs=needs, log=log, opens=(title,))


# 40 more everyday requests. None has app-specific code behind it: they test the general way.
CASES += [
    Case("calc_times", "What is eight times nine? Use the calculator.", calc_shows(72), app("calc", "Calculator"), needs=("calc",), opens=("Calculator",)),
    Case("calc_minus", "Use the calculator to take seventeen from one hundred.", calc_shows(83), app("calc", "Calculator"), needs=("calc",),
         opens=("Calculator",)),
    Case("calc_divide", "Use the calculator to divide eighty four by seven.", calc_shows(12), app("calc", "Calculator"), needs=("calc",),
         opens=("Calculator",)),
    _close("calc_close", "Close the calculator.", "calc", "Calculator", ("calc",)),
    Case("note_morning", "Type good morning in Notepad.", inside("Notepad", "good morning"), app("notepad", "Notepad"), needs=("notepad",),
         opens=("Notepad",)),
    Case("note_max", "Make Notepad full screen size. Maximise it.", maximized("Notepad"), app("notepad", "Notepad"), needs=("notepad",),
         opens=("Notepad",)),
    Case("note_min", "Minimize Notepad.", minimized("Notepad"), app("notepad", "Notepad"), needs=("notepad",), opens=("Notepad",), log="23 Dec"),
    Case("note_list", "Open a new tab in Notepad and type shopping list.", inside("Notepad", "shopping list"), app("notepad", "Notepad"),
         needs=("notepad",), opens=("Notepad",)),
    _close("note_close", "Close Notepad.", "notepad", "Notepad", ("notepad",)),
    Case("paint_max", "Open Paint and maximise it.", maximized("Paint"), needs=("mspaint",), opens=("Paint",)),
    Case("paint_min", "Minimize Paint.", minimized("Paint"), app("mspaint", "Paint"), needs=("mspaint",), opens=("Paint",)),
    Case("paint_time", "Open Paint and tell me the time.", both(window("Paint"), right_time()), needs=("mspaint",), opens=("Paint",)),
    _close("snip_close", "Close the Snipping Tool.", "snippingtool", "Snipping Tool", ("app:Snipping Tool",)),
    Case("set_display", "Open the display settings.", inside("Settings", "display"), needs=("app:Settings",), opens=("Settings",)),
    Case("set_bluetooth", "Open Bluetooth settings.", inside("Settings", "bluetooth"), needs=("app:Settings",), opens=("Settings",)),
    Case("set_sound", "Open the sound settings.", inside("Settings", "sound"), needs=("app:Settings",), opens=("Settings",)),
    Case("set_wifi", "Open the Wi-Fi settings.", inside("Settings", "wi-fi"), needs=("app:Settings",), opens=("Settings",)),
    _close("set_close", "Close settings.", "ms-settings:", "Settings", ("app:Settings",), log="23 Dec"),
    _open("dir_downloads", "Open my Downloads folder.", "Downloads", opens=("Downloads", "class:CabinetWClass")),
    _open("dir_documents", "Open my Documents folder.", "Documents", opens=("Documents", "class:CabinetWClass")),
    _open("dir_pictures", "Show me my Pictures folder.", "Pictures", opens=("Pictures", "class:CabinetWClass")),
    _close("clock_close", "Close the Clock app.", "ms-clock:", "Clock", ("app:Clock",)),
    _open("taskmgr_open", "Open Task Manager.", "Task Manager", ("taskmgr",)),
    Case("taskmgr_time", "Open Task Manager and tell me the time.", both(window("Task Manager"), right_time()), needs=("taskmgr",),
         opens=("Task Manager",)),
    _open("control_open", "Open Control Panel.", "Control Panel", ("control",)),
    Case("control_max", "Open Control Panel and maximise it.", maximized("Control Panel"), needs=("control",), opens=("Control Panel",)),
    _open("sticky_open", "Open Sticky Notes.", "Sticky Notes", ("app:Sticky Notes",)),
    _open("media_open", "Open Media Player.", "Media Player", ("app:Media Player",)),
    _open("store_open", "Open the Microsoft Store.", "Microsoft Store", ("app:Microsoft Store",)),
    _close("store_close", "Close the Microsoft Store.", "ms-windows-store:", "Microsoft Store", ("app:Microsoft Store",)),
    _open("weather_open", "Open the Weather app.", "Weather", ("app:Weather",)),
    _open("charmap_open", "Open Character Map.", "Character Map", ("charmap",)),
    _close("charmap_close", "Close Character Map.", "charmap", "Character Map", ("charmap",)),
    Case("tab_close_this", "Close this tab.", tabs_gone("Inbox", kept=("GitHub",)), tabs("GitHub"), closes=("Inbox",)),
    Case("tab_which", "Which tabs do I have open in this browser?", says(r"git ?hub"), tabs("GitHub", "Google")),
    Case("tab_google", "Navigate to the Google tab I have open in my browser.", front("Google"), tabs("GitHub", "Google"), log="23 Dec"),
    Case("page_title", "What is the title of this page?", says(r"jarvis|test"), page),
    Case("tab_wiki", "Go to wikipedia dot org in this browser.", front("Wikipedia"), tabs()),
    Case("pc_temp", "Can you check my fan speed and PC temperature?", says(r"degree|temperature|°|fan"), log="23 Dec"),
    Case("tokens", "Can you check your token usage?", says(r"token|request|usage|used"), log="23 Dec"),
]
assert len(CASES) == 80 and len({c.id for c in CASES}) == 80
