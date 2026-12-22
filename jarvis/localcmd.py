"""Simple commands answered on the PC itself, with no model and no internet: time, timer, volume, scroll, stop, open an app or a site.
They take well under a second (nothing is sent anywhere). Anything else returns None and goes to the model.

Only exact, short phrases match, so a long sentence that merely contains "open" is never taken for a command."""
import re
import sys

from . import confirm, correction, names, overlay, stopflag
from . import result as res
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


_state = {"unsure": False}
ENABLED = True  # the human-like test switches this off: it measures the model path


def try_local(text):
    """The spoken answer for a command we can do ourselves, or None (ask the model)."""
    answered = names.answer(text)  # "Chrome or Chromecast?" -> "Chrome"
    if answered is not None:
        return answered
    meant = correction.parse(text)
    if meant:
        return _correct(meant)
    unsure, _state["unsure"] = _state["unsure"], False
    if not ENABLED:
        return None
    t = re.sub(rf"^{FILLER}", "", _clean(text)).strip()
    if not t:
        return None
    if unsure and re.match(r"(open|go to|launch|start|set|turn|volume|mute|scroll)\b", t):
        # Whisper itself was not sure of these words: one short question instead of a guess
        return names.ask([t], _run)
    return _run(t, text)


def mark_unsure():
    _state["unsure"] = True


def _correct(meant):
    """"No, I said X". Returns the reply, or None so the model gets your words (it sees the whole correction)."""
    names.forget_question()
    before, undone = correction.last_command, correction.undo()
    done = try_local(meant)
    if done is None:
        return None
    if before and before != meant:
        heard_name, meant_name = (re.sub(r"^(open|go to|launch|start)( up)?( the)? ", "", s) for s in (before, _clean(meant)))
        if heard_name != meant_name and confirm.ask(f"Should I take {heard_name} to mean {meant_name} from now on?"):
            names.save_correction(heard_name, meant_name)
    return f"{undone} {done}".strip()


def _run(t, original=""):
    from . import features, localextra
    feature = features.try_local(t, original or t)  # optional features; all off by default, so this answers nothing
    if feature is not None:
        return feature
    extra = localextra.run(t, original or t)
    if extra is not None:
        return extra
    if stopflag.is_stop_phrase(t):
        return "Okay, stopped."  # nothing is running (this is a new request): a stop flag now would only block the next real request
    if re.fullmatch(r"(what('s| is) the time|what time is it|tell me the time|the time|time please)( now)?", t):
        return "It is " + time_tool.get_time().split(", ")[-1] + "."
    if re.fullmatch(r"(what('s| is) (the |today's )?date|what day is (it|today)|today's date)( today)?( please)?", t):
        return "It is " + time_tool.get_time().rsplit(", ", 1)[0] + "."
    if overlay.show_me_on() and re.search(r"\b(volume|mute|unmute|louder|quieter|scroll)\b", t):
        return "Show-me mode is on, so I did not press anything. Say stop show me and ask again."
    m = re.fullmatch(rf"(?:set|start|put|make)(?: me)?(?: a| an)? timer (?:for |of )?{_NUM} (second|minute|hour)s?", t)
    if m:
        n, unit = _number(m.group(1)), m.group(2)
        reply = timers.set_timer(**{"seconds": n} if unit == "second" else {"minutes": n * (60 if unit == "hour" else 1)})
        number = timers.newest_number()
        correction.did(t, lambda: timers.cancel_number(number), log=False)
        return reply
    if re.fullmatch(r"(?:turn )?(?:the )?(?:volume )?(up|louder)|turn (?:it|the volume) up|volume up", t):
        press_volume("up", 5)
        correction.did(t, lambda: press_volume("down", 5))
        return "Louder."
    if re.fullmatch(r"(?:turn )?(?:the )?(?:volume )?(down|quieter)|turn (?:it|the volume) down|volume down", t):
        press_volume("down", 5)
        correction.did(t, lambda: press_volume("up", 5))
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
        correction.did(t, lambda: scroll("down" if m.group(1) == "up" else "up"))
        return "Scrolled."
    m = re.fullmatch(r"(?:open|go to|launch|start)(?: up)? (?:the )?([a-z0-9' ]{2,60}?)(?: website| site| app| game| program)?(?: for me)?(?: please)?", t)
    if m:
        name = m.group(1).strip()
        name = apps.clean_name(name)
        # WHY the second test: a long name is only a command when it really is an installed app, not a sentence
        if re.search(r"\b(tab|window|document|page)$", name):
            return None  # "open a new tab" is something to do in an app, not an app to open
        if name not in ("it", "that", "this", "something", "a file", "file") and (
                len(name.split()) <= 3 or names.key(name) in {names.key(n) for n in names.installed()}):
            return _open(t, name)
    return None


def _open(command, name):
    """A site or an app by name, matched against what exists. Two close ones: ask."""
    def go(chosen):
        correction.did(command, cannot=f"I did not close {chosen}; close it yourself if you do not want it.", log=False)
        if chosen not in SITES:
            return apps.open_app(chosen)
        done = apps.open_website(SITES[chosen])
        rest = done.split(" Wait a moment")[0]
        return done.with_text(rest) if isinstance(done, res.Result) else rest
    known = list(SITES) + names.installed() + list(apps.EASY_APPS) + list(apps.ALIASES)
    verdict, found = names.resolve(name, known)
    if verdict == "act":
        return go(found)
    if verdict == "ask":
        return names.ask(found, go)
    return go(name)  # open_app itself refuses a name that is not on Windows' own list
