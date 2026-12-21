"""Simple commands answered on the PC itself, with no model and no internet: time, timer, volume, scroll, stop, open an app or a site.
They take well under a second (nothing is sent anywhere). Anything else returns None and goes to the model.

Only exact, short phrases match, so a long sentence that merely contains "open" is never taken for a command."""
import re
import sys

from . import stopflag
from .tools import apps, time_tool, timers

SITES = {"youtube": "https://www.youtube.com", "google": "https://www.google.com", "gmail": "https://mail.google.com",
         "github": "https://github.com", "whatsapp": "https://web.whatsapp.com", "wikipedia": "https://www.wikipedia.org",
         "netflix": "https://www.netflix.com", "maps": "https://maps.google.com", "google maps": "https://maps.google.com",
         "twitter": "https://x.com", "reddit": "https://www.reddit.com", "spotify": "https://open.spotify.com"}
FILLER = r"(?:(?:please|jarvis|hey|can you|could you|just|now)\s+)*"
_NUM = r"(\d+(?:\.\d+)?|a|an|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty|forty five|sixty)"
WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
         "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty five": 45, "sixty": 60}
VK = {"up": 0xAF, "down": 0xAE, "mute": 0xAD}


def _clean(text):
    t = re.sub(r"[^a-z0-9'. ]", " ", (text or "").lower())
    return " ".join(t.replace(".", " ").split())


def press_volume(key, times=1):
    """Windows media keys. A no-op elsewhere (tests replace it)."""
    if sys.platform != "win32":
        return
    import ctypes
    for _ in range(times):
        ctypes.windll.user32.keybd_event(VK[key], 0, 0, 0)
        ctypes.windll.user32.keybd_event(VK[key], 0, 2, 0)


def scroll(direction, clicks=5):
    if sys.platform != "win32":
        return
    import ctypes
    ctypes.windll.user32.mouse_event(0x0800, 0, 0, (120 * clicks) * (1 if direction == "up" else -1), 0)  # MOUSEEVENTF_WHEEL


def _number(token):
    return float(WORDS.get(token, token)) if token in WORDS else float(token)


ENABLED = True  # the human-like test switches this off: it measures the model path


def try_local(text):
    """The spoken answer for a command we can do ourselves, or None (ask the model)."""
    if not ENABLED:
        return None
    t = re.sub(rf"^{FILLER}", "", _clean(text)).strip()
    if not t:
        return None
    if stopflag.is_stop_phrase(t):
        return "Okay, stopped."  # nothing is running (this is a new request): a stop flag now would only block the next real request
    if re.fullmatch(r"(what('s| is) the time|what time is it|tell me the time|the time|time please)( now)?", t):
        return "It is " + time_tool.get_time().split(", ")[-1] + "."
    m = re.fullmatch(rf"(?:set|start|put|make)(?: me)?(?: a| an)? timer (?:for |of )?{_NUM} (second|minute|hour)s?", t)
    if m:
        n, unit = _number(m.group(1)), m.group(2)
        return timers.set_timer(**{"seconds": n} if unit == "second" else {"minutes": n * (60 if unit == "hour" else 1)})
    if re.fullmatch(r"(?:turn )?(?:the )?(?:volume )?(up|louder)|turn (?:it|the volume) up|volume up", t):
        press_volume("up", 5)
        return "Louder."
    if re.fullmatch(r"(?:turn )?(?:the )?(?:volume )?(down|quieter)|turn (?:it|the volume) down|volume down", t):
        press_volume("down", 5)
        return "Quieter."
    if re.fullmatch(r"(mute|unmute)( the sound| the volume| it)?|toggle mute", t):
        press_volume("mute")
        return "Done."
    m = re.fullmatch(r"(?:set |turn )?(?:the )?volume (?:to |at )?(\d{1,3})(?: percent)?", t)
    if m:
        level = max(0, min(100, int(m.group(1))))
        press_volume("down", 50)  # every key press is 2%: go to the bottom, then up
        press_volume("up", level // 2)
        return f"Volume {level} percent."
    m = re.fullmatch(r"scroll (up|down)(?: a bit| a little| some| more)?", t)
    if m:
        scroll(m.group(1))
        return "Scrolled."
    m = re.fullmatch(r"(?:open|go to|launch|start)(?: up)? (?:the )?([a-z0-9 ]{2,30}?)(?: website| site| app)?", t)
    if m:
        name = m.group(1).strip()
        if name in SITES:
            return apps.open_website(SITES[name])
        if len(name.split()) <= 2 and name not in ("it", "that", "this", "something", "a file", "file"):
            return apps.open_app(name)
    return None
