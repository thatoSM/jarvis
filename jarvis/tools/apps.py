import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser

from .. import actionlog, config, confirm, intent, names, overlay, sight, winfocus
from .. import result as res
from ..confirm import destructive
from ..winproc import NO_WINDOW

# Any app can be opened, but the model never supplies a command line: only a plain app NAME that Windows' own "start" resolves
# (Start Menu / App Paths). Typing a command into a terminal is what asks first (jarvis/myrules.py), not opening one.
# Opening any installed app is harmless (close it again), so none asks. Risky things ASK later
# at the action itself (send, delete, install, settings...).
EASY_APPS = {
    "chrome": "chrome", "google chrome": "chrome", "edge": "msedge", "microsoft edge": "msedge", "firefox": "firefox",
    "brave": "brave", "file explorer": "explorer", "explorer": "explorer",
    "command prompt": "cmd", "cmd": "cmd", "powershell": "powershell",
}
# Names that Start Menu search understands but are not their program name
ALIASES = {"notepad": "notepad", "calculator": "calc", "calc": "calc", "paint": "mspaint", "word": "winword", "excel": "excel",
           "powerpoint": "powerpnt", "visual studio code": "code", "vs code": "code", "settings": "ms-settings:",
           "control panel": "control.exe"}
# what Windows calls the program -> what the Start Menu calls the app
PROGRAM_NAMES = {"mspaint": "paint", "calc": "calculator", "explorer": "file explorer", "snippingtool": "snipping tool",
                 "winword": "word", "powerpnt": "powerpoint", "msedge": "microsoft edge", "systemsettings": "settings",
                 "taskmgr": "task manager", "win32calc": "calculator", "calculatorapp": "calculator", "calculator app": "calculator"}
_PLAIN_NAME = re.compile(r"^[\w .\-+()']{1,60}$")  # no & | < > ^ % quotes or path tricks: cmd would treat them as commands


FILLER_WORDS = {"game", "app", "application", "program", "the", "a", "my", "please", "for", "me", "up", "now"}
APPEAR_SECONDS = 6.0
LAUNCHER_SECONDS = 18.0  # game launchers are slow to show a window (and this stays under TOOL_GIVE_UP)
LAUNCHERS = ("league of legends", "riot client", "steam", "epic games launcher", "valorant", "battle.net", "ea", "ubisoft connect")
RELATED_WINDOWS = {"league of legends": ("riot client",), "valorant": ("riot client",)}
BROWSERS = ("chrome", "google chrome", "msedge", "edge", "microsoft edge", "firefox", "brave")
_can_verify = sys.platform == "win32" and not config.UNDER_TEST  # tests switch it on with a fake window list


def clean_name(spoken: str) -> str:
    """"open League of Legends game for me" -> "League of Legends". An installed name that matches as said is kept."""
    said = spoken.strip().rstrip(".!?")
    program = said.lower().removesuffix(".exe")
    if program in PROGRAM_NAMES:
        return PROGRAM_NAMES[program]
    words = said.split()
    if not any(w.lower() in FILLER_WORDS for w in words):
        return said  # nothing to strip: no need to read the app list
    if names.key(said) in {names.key(n) for n in names.installed()}:
        return said
    while words and words[0].lower() in FILLER_WORDS:
        words.pop(0)
    while words and words[-1].lower() in FILLER_WORDS:
        words.pop()
    return " ".join(words) or said


def resolves(listed=None):
    """(how many installed apps their own name finds, how many there are, the ones it does not)."""
    listed = names.installed() if listed is None else listed
    known = listed + list(EASY_APPS) + list(ALIASES)
    missed = []
    for name in listed:
        verdict, found = names.resolve(clean_name(name), known)
        if verdict != "act" or names.key(found) != names.key(name):
            missed.append(name)
    return len(listed) - len(missed), len(listed), missed


def _window_of(*wanted):
    """A matcher for window titles that belong to the app (not any web page that mentions it)."""
    keys = [w.lower() for w in wanted if w]

    def match(title):
        t = (title or "").lower().replace("\u200b", "")
        return any(t == k or t.startswith(k + " - ") or t.endswith("- " + k) or t.endswith(" " + k) for k in keys)
    return match


def _appeared(before, sleep=time.sleep, seconds=None) -> bool:
    end = time.monotonic() + (APPEAR_SECONDS if seconds is None else seconds)
    while time.monotonic() < end:
        if any(h not in before for h, _t in winfocus.windows()):
            return True
        sleep(0.1)
    return False


def _check_app(app_name: str):
    if overlay.show_me_on():
        return res.refused(f"Show-me mode is on, so I opened nothing. Tell the user: press the Windows key, type {app_name}, press Enter.", "show_me")
    if not _PLAIN_NAME.match(app_name.strip()):
        return res.refused(f"'{app_name}' is not a plain app name, so I won't open it.", "bad_name", say="That is not a plain app name, so I won't open it.")


def _needs_question(app_name: str) -> bool:
    return False


# "Open Spotify and ..." while you are still talking: something follows the name, so the name itself is finished
_FIRST_PART = re.compile(r"(?:(?:hey|ok|okay|jarvis|please|so|can you|could you|will you|i want you to)[\s,.]+)*(?:open|launch|start)(?: up)?\s+"
                         r"([\w .\-+']{2,40}?)[\s,]+(?:and|then|so|because)\b", re.I)
_opening, _opening_lock = {}, threading.Lock()  # name -> Event: an app being opened right now is never started a second time


def named_first(words: str) -> str:
    """The installed app that the words so far ask to open, once something else follows it. "" for everything less certain:
    opening an app early must never be a guess."""
    found = _FIRST_PART.match((words or "").strip())
    if not found:
        return ""
    said = clean_name(found[1])
    known = {names.key(n) for n in [*names.installed(), *EASY_APPS, *ALIASES]}
    return said if names.key(said) in known and names.key(said) not in map(names.key, LAUNCHERS) else ""


@destructive("Open {app_name}?", precheck=_check_app, ask_if=lambda app_name: _needs_question(app_name))  # late lookup: tests can switch the question back on
def open_app(app_name: str) -> str:
    """Open an application on the user's PC by its name, like 'notepad', 'chrome', 'spotify' or 'word'.

    Args:
        app_name: Its plain name, as in the Start Menu.
    """
    app_name = clean_name(app_name)
    key = app_name.strip().lower()
    with _opening_lock:
        busy = _opening.get(key)
        if busy is None:
            _opening[key] = threading.Event()
    if busy is not None:
        busy.wait(LAUNCHER_SECONDS)  # started while you were still talking: its window is brought forward below
        return _open_app(app_name, key)
    try:
        return _open_app(app_name, key)
    finally:
        _opening.pop(key).set()


def _open_app(app_name, key):
    if problem := _check_app(app_name):
        return problem
    from .. import appwindow  # imported late: it loads most of the program
    if appwindow.is_mine(app_name):
        return appwindow.bring_up()
    target = EASY_APPS.get(key) or ALIASES.get(key)
    if not target:
        listed = names.installed()
        verdict, found = names.resolve(app_name, listed + list(EASY_APPS) + list(ALIASES))
        if verdict == "ask":
            question = names.ask(found, open_app)
            return res.asked(f"Nothing was opened. Ask the user exactly this: {question}", say=question)
        if verdict == "unknown" and len(listed) >= names.FULL_LIST and not shutil.which(key):
            # WHY: a program that is open but not in the Start Menu (run from a folder) is not "not installed"
            named = _window_of(key)
            if _can_verify and winfocus.focus(lambda title: not winfocus.is_browser(title) and named(title)):
                return res.ok(f"{app_name} is already open: I brought it to the front. Now do the rest of what was asked.", "its window is in front")
            return _by_search(app_name) or res.failed(f"Nothing was opened: there is no app called {app_name} on this PC. Ask the user to say the name again.",
                                                     "not_found", "the installed apps", say=f"There is no app called {app_name} on this PC.")
        key = found.lower() if verdict == "act" else key
        target = EASY_APPS.get(key) or ALIASES.get(key) or (found if verdict == "act" else app_name.strip())
    before = set()
    wanted = _window_of(key, str(target), *RELATED_WINDOWS.get(key, ()))
    if key not in BROWSERS:  # WHY: a browser tab called "YouTube - Google Chrome" is the website, not the app
        titled = wanted
        wanted = lambda title: not winfocus.is_browser(title) and titled(title)
    launcher = key in LAUNCHERS
    if _can_verify:
        if winfocus.focus(wanted):
            return res.ok(f"{key} was already open: I brought it to the front.", "its window is in front")
        before = {h for h, _t in winfocus.windows()}
    appid = None if config.UNDER_TEST else names.app_id(key) or names.app_id(str(target))
    try:
        # 'start' (via cmd) finds apps on the Windows PATH/App Paths/Start Menu; no shell=True, and the name
        # was checked above to contain no characters that cmd treats as commands.
        if appid:  # every Start Menu app, Store apps included, opens through the AppsFolder
            subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + appid], creationflags=NO_WINDOW)
        else:
            subprocess.Popen(["cmd", "/c", "start", "", target], creationflags=NO_WINDOW)
    except OSError as err:
        return res.failed(f"Couldn't open {key}: {err}", "start_failed", say=f"I could not open {key}.")
    if _can_verify and not _appeared(before, seconds=LAUNCHER_SECONDS if launcher else None):
        if winfocus.focus(wanted):
            return res.ok(f"{key} was already open: I brought it to the front.", "its window is in front")
        if launcher:  # WHY: searching and starting it again would only start a second launcher
            actionlog.record(f"started {key}", cannot=f"I did not close {key}; close it yourself if you do not want it.")
            return res.unconfirmed(f"I started {key}, but its window is not up yet: launchers can take a minute.", "no_window_yet", say=f"I started {key}, but its window is not up yet.")
        return _by_search(key) or res.unconfirmed(f"I could not confirm that {key} opened: no new window appeared, so do not say it is open.", "no_window",
                                                   say=f"I could not confirm that {key} opened.")
    actionlog.record(f"opened {key}", cannot=f"I did not close {key}; close it yourself if you do not want it.")
    return res.ok(f"Opened {key}.", "a new window appeared" if _can_verify else "Windows took the start command")


def _by_search(name: str):
    """The backup: Windows search. None when it cannot be used here."""
    if not _can_verify or _check_app(name):
        return None
    from .. import winsearch
    result = winsearch.run(name)
    if res.of(result).status == res.OK:
        actionlog.record(f"opened {name}", cannot=f"I did not close {name}; close it yourself if you do not want it.")
    return result


def windows_search(query: str) -> str:
    """Open something with Windows search: presses the Windows key, types the name, checks the top result and presses Enter. Use it when open_app could not open an app, or when the user says "search for X on the taskbar / in Windows".

    Args:
        query: The name of the app, setting or file to open.
    """
    from .. import stopflag, winsearch
    if (stopped := stopflag.refusal()) is not None:
        return stopped
    query = clean_name(query)
    if problem := _check_app(query):
        return problem
    from .. import appwindow
    if appwindow.is_mine(query):
        return appwindow.bring_up()
    if query.lower() == "control panel":  # Windows search does not list it as an installed app
        return open_app(query)
    return winsearch.run(query)


def _check_url(url: str):
    if not re.match(r"^https?://[^\s]+$", url.strip(), re.I):
        return res.refused("I can only open web addresses that start with http:// or https://.", "bad_address", say="I can only open web addresses.")


_NEXT_TO = re.compile(r"\b(?:next to|beside|alongside|side by side with|in the same (?:window|browser) as)\b(.*)|"
                      r"\bin the same (?:window|browser)\b|\bside by side\b", re.I)
_PLACE_WORDS = {"the", "that", "this", "it", "its", "my", "your", "page", "tab", "search", "window", "browser", "one", "site", "website",
                "you", "just", "had", "have", "open", "opened", "there", "please", "right", "and", "with", "same", "other", "a", "of"}


def _beside(url: str, words: str) -> str | None:
    """You asked for it next to a page in Jarvis's own window: open it there. Returns that page's title, or None."""
    from ..browser import engine
    asked = _NEXT_TO.search(words or "")
    if not asked:
        return None
    names = [w for w in re.findall(r"[a-z0-9]{3,}", (asked[1] or "").lower()) if w not in _PLACE_WORDS]
    try:
        return engine.open_beside(url, names)
    except Exception as err:
        print(f"(could not open it in my own window: {str(err).splitlines()[0][:150]})")
        return None


_ERROR_TITLE = re.compile(r"^(?:wikimedia error|bad title\b|error\b|404\b|403\b|500\b|502\b|503\b|page not found|not found\b|access denied|"
                          r"this site can.t be reached|this page isn.t (?:working|available))", re.I)


_NOT_YET = re.compile(r"^(?:new tab|untitled|loading|about:blank|https?://|www\.)", re.I)


def _error_page(before: str) -> str:
    """The title of the page that just came to the front, when it is an error page."""
    end = time.monotonic() + 6.0
    while True:
        title = sight.foreground_title() or ""
        if _ERROR_TITLE.match(title):
            return title[:60]
        loaded = title and title != before and not _NOT_YET.match(title)
        if loaded or time.monotonic() > end:
            return ""
        time.sleep(0.3)


_A_TAB = re.compile(r"\bnew tab\b|\btab (?:next to|beside)\b", re.I)


def _in_a_tab(url: str, words: str, front: str) -> bool:
    """You asked for a tab beside the page in front: open it in that very window. The browser's own "open this address" picks any window."""
    if not (_can_verify and (_NEXT_TO.search(words) or _A_TAB.search(words)) and winfocus.is_browser(front)):
        return False
    from .. import winsearch
    keyboard, Key = winsearch._keys()
    letter = "l" if front.lower().startswith("new tab") else "t"  # the empty tab may be open already
    with keyboard.pressed(Key.ctrl):
        keyboard.press(letter)
        keyboard.release(letter)
    time.sleep(0.5)
    winsearch.type_text(url)
    time.sleep(0.2)
    winsearch.press("enter")
    return True


BROWSER_SECONDS, BROWSER_START_SECONDS = 2.0, 10.0  # the longest an open browser gets to show the page, and one that still has to start


def _start_browser(url: str) -> bool:
    """Your chosen browser (config.PC_BROWSER, Edge unless you changed it), else the Windows default. BROWSER is the usual override."""
    if sys.platform == "win32" and not config.UNDER_TEST and config.PC_BROWSER != "default" and not os.getenv("BROWSER"):
        import winreg
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                program = winreg.QueryValue(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{config.PC_BROWSER}.exe")
                subprocess.Popen([program.strip('"'), url], creationflags=NO_WINDOW)
                return True
            except OSError:
                continue
    return webbrowser.open(url)


def _site_name(url: str) -> str:
    parts = (urllib.parse.urlparse(url).hostname or "").split(".")
    while len(parts) > 1 and parts[-1] in ("com", "org", "net", "co", "za", "uk", "io", "ac", "gov"):
        parts.pop()
    return parts[-1] if parts else ""


def _browser_came(before, url: str = "") -> bool:
    """A new window or a new title shows at once. After BROWSER_SECONDS a browser in front is enough: the page may have the same title."""
    handles, front, title = before
    began = time.monotonic()
    while True:
        now = sight.foreground_title()
        if winfocus.is_browser(now):
            if winfocus.front() not in handles or (winfocus.front(), now) != (front, title):
                return True
            # WHY: a browser that was already in front proves nothing, unless it already shows that site
            if time.monotonic() - began >= BROWSER_SECONDS and _site_name(url) in now.lower():
                return True
            if time.monotonic() - began >= BROWSER_START_SECONDS:
                return False
        elif time.monotonic() - began >= BROWSER_START_SECONDS:
            return False
        time.sleep(0.05)


_NEWEST = re.compile(r"\b(newest|latest|most recent|last)\b.*\b(video|upload)", re.I)
_CHANNEL_FRONT = re.compile(r"(?i)^(https?://(?:www\.|m\.)?youtube\.com/(?:@[^/?#]+|(?:channel|c|user)/[^/?#]+))(?:/featured)?/?$")


def _dated_list(url: str, words: str) -> str:
    """WHY: the newest video is the first on a channel's list by date; its front page shows whatever the channel likes."""
    return f"{found[1]}/videos" if _NEWEST.search(words) and (found := _CHANNEL_FRONT.match(url)) else url


_NOT_THE_FIRST = re.compile(r"(?i)\b(?:second|third|fourth|2nd|3rd|before|previous|next|oldest)\b")


def first_is_the_newest(url, words) -> bool:
    """WHY: asked for the newest on the channel's list by date, the model picked the 6th video and called it the newest."""
    by_date = re.search(r"(?i)youtube\.com/(?:@|c/|channel/|user/)[^?#]*/videos\b", str(url or ""))
    return bool(by_date and _NEWEST.search(words or "") and not _NOT_THE_FIRST.search(words or ""))


def one_item_not_a_list(url, words: str) -> bool:
    """WHY: "the newest" counted on a video's own page was one of its suggestions."""
    url = str(url or "")
    by_date = re.search(r"(?i)youtube\.com/(?:@|c/|channel/|user/)[^?#]*/(?:videos|streams|shorts)\b", url)
    return bool(_NEWEST.search(words or "") and re.search(r"(?i)youtube\.com\b", url) and not by_date)  # a search or home page is not by date


def open_website(url: str) -> str:
    """Open a web address in the user's browser (Edge, unless they chose another). Use this to go to a site, then pc_look to see the page.

    Args:
        url: The full address, starting with https://
    """
    if problem := _check_url(url):  # opening a page is reversible (close the tab), so no yes/no, but only real web addresses
        return problem
    request = confirm.current()
    url = _dated_list(url.strip(), intent.heard() or request.words or "")
    if title := _beside(url.strip(), intent.heard() or request.words):
        actionlog.record(f"opened {url.strip()[:60]}", cannot="Close that tab if you do not want it.")
        return res.ok(f"Opened {url.strip()} in a new tab of Jarvis's own window, the same window as the page {title!r}. "
                      "Use web_look if you need to see it.", "a new tab in the same window", say=f"Opened it next to {title}.")
    before = {h for h, _t in winfocus.windows()}, winfocus.front(), sight.foreground_title()
    if not (_in_a_tab(url.strip(), intent.heard() or request.words or "", before[2]) or _start_browser(url.strip())):  # False = this PC has no browser it can start: say so instead of claiming it opened
        return res.failed("I could not start a web browser on this PC, so nothing opened.", "no_browser")
    actionlog.record(f"opened {url.strip()[:60]}", cannot="Close that browser tab if you do not want it.")
    request.apart = True
    if _can_verify and not _browser_came(before, url.strip()):
        return res.unconfirmed(f"I asked the browser to open {url.strip()}, but no browser window came to the front. Do not say it is open.", "no_window",
                               say="I asked the browser to open it, but I don't see it.")
    if _can_verify and (shown := _error_page(before[2])):
        return res.partial(f"Opened {url.strip()}, but the page shows an error: {shown!r}. Do not say it is open: that way failed, so search for the page instead (web_search).",
                           "error_page", say="The page did not load: it shows an error.")
    words = intent.heard() or request.words or ""
    if "youtube.com" in url.lower() and "/watch" not in url and re.search(r"\b(play|put on|watch)\b", words, re.I):
        # WHY not "ok": he opened a channel's list of videos and said the newest one was on
        return res.partial(f"Opened {url.strip()}. NOT DONE: this is a list of videos, not the video, and nothing is playing. Open the one asked for with "
                           "pc_open_link: for the newest or latest, pc_open_link(number=1, address_has='watch') on the list by date.",
                           "not_playing_yet", say="The page is open, but the video is not playing yet.")
    return res.ok(f"Opened {url.strip()} in the user's normal browser. It may not be in the same window as any page they mentioned, "
                  "so never say alongside, next to or beside. Wait a moment, then use pc_look.",
                  "the browser took the address", say="Opened it in the browser.")
