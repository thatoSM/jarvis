"""Quiet time: Jarvis makes no sound; what he would say is still shown on screen.

Three reasons, any one is enough: "do not disturb", your quiet hours, a call. The only thing that is still heard is a
reminder you marked urgent. A full-screen game is different: you talk to him while you play, so answers and results you
asked for are heard, and only what he would say unasked is held back (hold_unasked). Your choices are in data\\quiet.json (the tray is another program and
uses the same file). Written from scratch for Jarvis."""
import json
import re
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime

from . import config
from . import result as res

DEFAULT_END = "07:00"  # "quiet after 23:00" says nothing about the morning
LOOK_EVERY = 2.0  # seconds: muted() is asked for every piece of sound, so the answer is kept this long
# WHY a list: some programs hold the microphone all day (recorders, noise removal). Only these mean "you are in a call".
CALL_APPS = ("teams", "zoom", "discord", "skype", "whatsapp", "slack", "webex", "telegram", "signal",
             "chrome", "msedge", "firefox", "brave", "opera")
_MIC_KEY = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
_seen = {"at": float("-inf"), "why": None}
_urgent = 0  # > 0 while an urgent reminder is being said
_lock = threading.Lock()


def _file():
    return config.DATA_DIR / "quiet.json"


def settings() -> dict:
    try:
        value = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _save(**changes):
    kept = {k: v for k, v in {**settings(), **changes}.items() if v is not None}
    _file().parent.mkdir(parents=True, exist_ok=True)
    _file().write_text(json.dumps(kept), encoding="utf-8")
    _seen["at"] = float("-inf")  # a change counts at once


def dnd_on(now=None) -> bool:
    until = settings().get("dnd")  # True = until you say so, a number = until that time
    return until is True or (isinstance(until, (int, float)) and (time.time() if now is None else now) < until)


def set_dnd(on: bool, minutes: float = 0):
    _save(dnd=(time.time() + minutes * 60 if minutes else True) if on else None)


def in_hours(now=None) -> bool:
    start, end = settings().get("from"), settings().get("to")
    if not start or not end:
        return False
    clock = f"{now or datetime.now():%H:%M}"
    return start <= clock < end if start <= end else clock >= start or clock < end  # the second: over midnight


def _apps_using_mic() -> list:
    """Windows notes who uses the microphone (Settings > Privacy > Microphone): a stop time of 0 means "right now"."""
    if sys.platform != "win32" or config.UNDER_TEST:
        return []
    import winreg
    found = []

    def walk(path):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
                for i in range(winreg.QueryInfoKey(key)[0]):
                    name = winreg.EnumKey(key, i)
                    if name == "NonPackaged":  # ordinary programs, one key per .exe path with # for \
                        walk(f"{path}\\{name}")
                        continue
                    try:
                        with winreg.OpenKey(key, name) as app:
                            if winreg.QueryValueEx(app, "LastUsedTimeStop")[0] == 0:
                                found.append(name)
                    except OSError:
                        pass
        except OSError:
            pass
    walk(_MIC_KEY)
    return found


def in_call(apps=None) -> bool:
    for name in _apps_using_mic() if apps is None else apps:
        program = name.lower().split("#")[-1].split("_")[0]  # the .exe, or the package name without its id
        if any(app in program for app in CALL_APPS):
            return True
    return False


def in_game() -> bool:
    if sys.platform != "win32" or config.UNDER_TEST:
        return False
    from . import games
    return games.running()


def reason(now=None):
    """Why he is silent, in words, or None."""
    if dnd_on():
        return "do not disturb is on"
    if in_hours(now):
        return f"it is quiet hours ({settings()['from']} to {settings()['to']})"
    if quiet_in_calls():
        try:
            if in_call():
                return "you are in a call"
        except Exception:
            pass  # if Windows cannot be asked, he talks as usual
    return None


def quiet_in_calls() -> bool:
    kept = settings()
    # WHY "games" not there: one switch did both then, and "turn off quiet in games" wrote it (29 December): calls stay quiet
    return kept.get("auto", True) if "games" in kept else True


def quiet_in_games() -> bool:
    kept = settings()
    return kept.get("games", kept.get("auto", True))


def hold_unasked() -> bool:
    """For news, tips and alerts only: a game is running and you did not ask for this, so it is shown, not said."""
    try:
        return quiet_in_games() and in_game()
    except Exception:
        return False


def muted() -> bool:
    if _urgent:
        return False
    if time.monotonic() - _seen["at"] >= LOOK_EVERY:
        _seen.update(at=time.monotonic(), why=reason())
    return _seen["why"] is not None


def silence(samples):
    """The same sound, or the same length of nothing. WHY nothing and not "skip": subtitles, "stop" and the
    follow-up window all keep their timing."""
    return samples * 0 if muted() else samples


@contextmanager
def urgent():
    """Sound is allowed inside this block."""
    global _urgent
    with _lock:
        _urgent += 1
    try:
        yield
    finally:
        with _lock:
            _urgent -= 1


def is_urgent() -> bool:
    return _urgent > 0


# ---------- what you can say ----------
_WORDS = {w: n for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)}
_TIME = (r"(?:midnight|noon|midday|(?:\d{1,4}|" + "|".join(_WORDS) + r")(?: \d\d)?(?: o'?clock)?(?: ?[ap] ?m)?)"
         r"(?: (?:at night|tonight|in the (?:morning|evening|afternoon)))?")


def parse_time(text, start=False):
    """"11 pm", "23 00", "23:00", "midnight" -> "HH:MM", or None. start=True: a bare 6 to 11 means the evening."""
    t = " ".join(str(text).lower().replace(":", " ").replace(".", " ").split())
    if t in ("midnight", "noon", "midday"):
        return "00:00" if t == "midnight" else "12:00"
    m = re.match(r"(\d{1,4}|[a-z]+)(?: (\d\d))?(?: o'?clock)?(?: ?([ap]) ?m)?(?: (.*))?$", t)
    if not m or (not m.group(1).isdigit() and m.group(1) not in _WORDS):
        return None
    digits, minutes, half, rest = m.group(1), m.group(2), m.group(3), m.group(4) or ""
    if len(digits) > 2 and digits.isdigit():
        digits, minutes = digits[:-2], digits[-2:]
    hour, minute = int(_WORDS.get(digits, digits)), int(minutes or 0)
    if half == "p" or "evening" in rest or "afternoon" in rest or "night" in rest and 6 <= hour < 12:
        hour = hour % 12 + 12
    elif half == "a" or "morning" in rest:
        hour %= 12
    elif start and 6 <= hour < 12 and not digits.startswith("0"):
        hour += 12
    return f"{hour:02d}:{minute:02d}" if hour < 24 and minute < 60 else None


def _done(line):
    return res.ok(line, "saved your choice", say=line)


def set_hours(start, end=""):
    first, last = parse_time(start, start=True), parse_time(end) if end else DEFAULT_END
    if not first or not last or first == last:
        return res.asked("Quiet from what time until what time?", say="Quiet from what time until what time?")
    _save(**{"from": first, "to": last})
    return _done(f"Quiet from {first} to {last} every day. Replies show on screen; urgent reminders still ring.")


def hours_off():
    _save(**{"from": None, "to": None})
    return _done("Quiet hours are off.")


def dnd(on, minutes=0):
    set_dnd(on, minutes)
    if not on:
        why = reason()
        return _done("Do not disturb is off." + (f" I stay silent because {why}." if why else ""))
    how_long = f" for {minutes:g} minutes" if minutes else ""
    return _done(f"Do not disturb is on{how_long}. I will answer on screen without sound.")


def auto(on, calls=True, games=True):
    # WHY both always written: "games" being there is what says the two switches are now separate
    _save(auto=None if (on if calls else quiet_in_calls()) else False, games=on if games else quiet_in_games())
    if calls and games:
        return _done(f"Going quiet by myself in calls and full-screen games is {'on' if on else 'off'}.")
    if calls:
        return _done(f"Going quiet by myself in calls is {'on' if on else 'off'}.")
    return _done("During a game I answer you out loud and keep news and tips silent." if on else
                 "During a game I will say news and tips out loud too.")


def status():
    hours, why = settings(), reason()
    line = f"Quiet hours are {hours['from']} to {hours['to']}." if hours.get("from") else "You have no quiet hours set."
    return _done(line + (f" I am silent now because {why}." if why else " I am not silent now."))


def quiet_mode(action: str, start: str = "", end: str = "", minutes: float = 0) -> str:
    """Make Jarvis silent (replies on screen only) or let him speak again. Urgent reminders still sound.

    Args:
        action: 'hours' (every day from start to end), 'hours_off', 'dnd_on', 'dnd_off' or 'status'.
        start: For 'hours': HH:MM, 24 hour clock.
        end: For 'hours': HH:MM. Empty means 07:00.
        minutes: For 'dnd_on': how long. 0 means until switched off.
    """
    if action == "hours":
        return set_hours(start, end)
    if action == "hours_off":
        return hours_off()
    if action in ("dnd_on", "dnd_off"):
        return dnd(action == "dnd_on", float(minutes))
    return status()


_DND = r"(?:do not disturb|don't disturb(?: me)?|dnd)(?: mode)?"


def job(t: str):
    """What these words ask for, as a function not yet called. None = not about being quiet."""
    if m := re.fullmatch(rf"(?:(?:set |make )?(?:my )?quiet hours(?: are| to be)?(?: to| from| after)?|(?:be |stay |go )?quiet (?:after|from)) "
                         rf"({_TIME})(?: (?:to|until|till|and) ({_TIME}))?(?: every (?:day|night))?", t):
        return lambda: set_hours(m.group(1), m.group(2) or "")
    if re.fullmatch(r"(?:turn |switch )?(?:off (?:my |the )?quiet hours|(?:my |the )?quiet hours off)|(?:no|cancel|delete|remove|stop)(?: my| the)? quiet hours", t):
        return hours_off
    if re.fullmatch(r"(?:what|when) (?:are|is) (?:my |the )?quiet (?:hours|time)|why are you (?:so )?(?:quiet|silent)|quiet (?:mode )?status", t):
        return status
    if re.fullmatch(rf"(?:turn |switch )?off {_DND}|(?:turn |switch )?{_DND} off|(?:stop|end|cancel) {_DND}|you can (?:talk|speak|make noise)(?: again| now)+", t):
        return lambda: dnd(False)
    if m := re.fullmatch(rf"(?:turn |switch |go )?(?:on )?{_DND}(?: on)?(?: for (\d+|an|a|half an|{'|'.join(_WORDS)}) (minute|hour)s?)?", t):
        amount = {"a": 1, "an": 1, "half an": 0.5, **_WORDS}.get(m.group(1), m.group(1))
        minutes = float(amount) * (60 if m.group(2) == "hour" else 1) if m.group(1) else 0
        return lambda: dnd(True, minutes)
    if m := re.fullmatch(r"(?:turn |switch )?(?:(on|off) )?(auto(?:matic)? quiet|quiet (?:in|during) (?:calls|games)(?: and (?:calls|games))?)(?: (on|off))?", t):
        if state := m.group(1) or m.group(3):
            what = m.group(2)
            both = "auto" in what
            return lambda: auto(state == "on", calls=both or "calls" in what, games=both or "games" in what)
    if m := re.fullmatch(r"(?:make|mark) (?:it|that|(?:the |my )?(?:(.+?) )?(?:reminder|timer))(?: as)? urgent", t):
        from .tools import timers
        label = m.group(1) or ""
        if timers.any_running():
            return lambda: timers.mark_urgent(label)
    return None
