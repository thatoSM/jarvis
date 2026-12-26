"""Simple commands answered on the PC itself, with no model and no internet: time, timer, volume, scroll, stop, open an app or a site.
They take well under a second (nothing is sent anywhere). Anything else returns None and goes to the model.

Only exact, short phrases match, so a long sentence that merely contains "open" is never taken for a command."""
import re
import sys

from . import confirm, correction, mistakes, names, overlay, stopflag
from .browser import scripts
from . import hearing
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
TIME = r"(what('s| is) the time|what time is it|tell me the time|the time|time please)( now)?"
DATE = r"(what('s| is) (the |today's )?date|what day is (it|today)|today's date)( today)?( please)?"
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
    text = hearing.fix(text)  # you corrected these very words before
    unsure, _state["unsure"] = _state["unsure"], False
    if not ENABLED:
        return None
    t = _bare(text)
    if not t:
        return None
    if unsure and re.match(r"(open|go to|launch|start|set|turn|volume|mute|scroll)\b", t):
        # Whisper itself was not sure of these words: one short question instead of a guess
        return names.ask([t], _run)
    return _run(t, text)


def _bare(text):
    return re.sub(rf"^{FILLER}", "", _clean(text)).strip()


def matches(text) -> bool:
    """Would the PC do these words itself? Looks only: nothing is run. Live uses it to hold back Gemini's tool call.
    Stricter than try_local for "open ...": the name must be a site or an app this PC knows."""
    if names.would_answer(text):
        return True
    meant = correction.parse(text)
    if meant:
        return matches(meant)
    t = _bare(hearing.fix(text))
    return bool(ENABLED and t and next(_jobs(t, text, strict=True), None))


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


def _learned_otherwise(t, original):
    """You corrected what was done for these very words: the model does it now, knowing what was right. Only for jobs it has tools for."""
    return bool(re.match(r"(?:open|go to|launch|start)\b", t) or scripts.match(original or t)) and mistakes.corrected(original or t)


def _jobs(t, original="", strict=False):
    """Every way of doing `t` on the PC, best first, as functions not yet called."""
    from . import features, localextra, quiet, watchme
    if job := quiet.job(t):
        yield job
    if job := watchme.job(t, original or t):
        yield job
    yield from features.jobs(t, original or t)  # optional features; all off by default, so this yields nothing
    if job := localextra.job(t, original or t, strict):
        yield job
    if _learned_otherwise(t, original):
        return
    if job := _command(t, strict) or _more(t):
        yield job
    elif saved := scripts.match(original or t):
        yield lambda: scripts.replay(*saved)


def _plain_jobs(t, original):
    """While the live model listens the PC does only what needs no guessing: a stop, a whole-sentence "open X" or "close X",
    and the exact switches and commands the model has no tool for (chess, game mode, volume ...)."""
    from . import features, quiet, watchme, windowcmd
    if job := quiet.job(t):
        yield job
    if job := watchme.job(t, original):
        yield job
    yield from features.jobs(t, original or t)
    if _learned_otherwise(t, original):
        return
    if job := _command(t, strict=True):
        yield job
    elif t.startswith("close ") and (job := windowcmd.job(t)):
        yield job


def plain(text) -> bool:
    """Would the PC do these words itself while Live runs? Looks only."""
    t = _bare(text)
    return bool(names.would_answer(text) or (ENABLED and t and next(_plain_jobs(t, text), None)))


def try_plain(text):
    answered = names.answer(text)  # "Chrome or Chromecast?" -> "Chrome"
    if answered is not None or not ENABLED:
        return answered
    return next((reply for job in _plain_jobs(_bare(text), text) if (reply := job()) is not None), None)


def _run(t, original=""):
    for job in _jobs(t, original):
        answer = job()
        if answer is not None:
            return answer
    return None


def _timer(t, m):
    n, unit = _number(m.group(1)), m.group(2)
    reply = timers.set_timer(**{"seconds": n} if unit == "second" else {"minutes": n * (60 if unit == "hour" else 1)})
    number = timers.newest_number()
    correction.did(t, lambda: timers.cancel_number(number), log=False)
    return reply


def _volume_step(t, way):
    back = "down" if way == "up" else "up"
    press_volume(way, 5)
    correction.did(t, lambda: press_volume(back, 5))
    return "Louder." if way == "up" else "Quieter."


def _mute():
    press_volume("mute")
    return "Done."


def _level(level):
    press_volume("down", 50)  # every key press is 2%: go to the bottom, then up
    press_volume("up", level // 2)
    return f"Volume {level} percent."


def _scroll(t, way):
    scroll(way)
    correction.did(t, lambda: scroll("down" if way == "up" else "up"))
    return "Scrolled."


def _command(t, strict=False):
    if stopflag.is_stop_phrase(t):
        return lambda: "Okay, stopped."  # nothing is running (this is a new request): a stop flag now would only block the next real request
    if overlay.show_me_on() and re.search(r"\b(volume|mute|unmute|louder|quieter)\b", t):
        return lambda: "Show-me mode is on, so I did not press anything. Say stop show me and ask again."
    if re.fullmatch(r"(?:turn )?(?:the )?(?:volume )?(up|louder)|turn (?:it|the volume) up|volume up", t):
        return lambda: _volume_step(t, "up")
    if re.fullmatch(r"(?:turn )?(?:the )?(?:volume )?(down|quieter)|turn (?:it|the volume) down|volume down", t):
        return lambda: _volume_step(t, "down")
    if re.fullmatch(r"(mute|unmute)( the sound| the volume| it)?|toggle mute", t):
        return _mute
    if m := re.fullmatch(r"(?:set |turn )?(?:the )?volume (?:to |at )?(\d{1,3})(?: percent)?", t):
        return lambda: _level(max(0, min(100, int(m.group(1)))))
    m = re.fullmatch(r"(?:open|go to|launch|start)(?: up)? (?:the )?([a-z0-9' ]{2,60}?)( website| site| app| application| game| program)?"
                     r"(?: on (?:my|the) (?:pc|computer|laptop))?(?: for me)?(?: please)?", t)
    if m:
        name = apps.clean_name(m.group(1).strip())
        wants_app = (m.group(2) or "").strip() in ("app", "application")  # WHY: "app" means the installed app, never the website
        if re.search(r"\b(tab|window|document|page)$", name):
            return None  # "open a new tab" is something to do in an app, not an app to open
        if name in ("it", "that", "this", "something", "a file", "file"):
            return None
        installed = names.key(name) in {names.key(n) for n in names.installed()}
        # WHY: "open youtube and search cats" is more than opening something, so it is the model's
        if not installed and re.search(r"\b(and|then|search|type|play)\b", name):
            return None
        # WHY the second test: a long name is only a command when it really is an installed app, not a sentence
        if not (installed or len(name.split()) <= 3):
            return None
        if strict and names.resolve(name, _known())[0] not in ("act", "ask"):
            return None
        return lambda: _open_the_app(t, name) if wants_app else _open(t, name)
    return None


def _more(t):
    """More that needs no model: used only when the live model is not the one listening."""
    if re.fullmatch(TIME, t):
        return lambda: "It is " + time_tool.get_time().split(", ")[-1] + "."
    if re.fullmatch(DATE, t):
        return lambda: "It is " + time_tool.get_time().rsplit(", ", 1)[0] + "."
    if overlay.show_me_on() and t.startswith("scroll "):
        return lambda: "Show-me mode is on, so I did not press anything. Say stop show me and ask again."
    if m := re.fullmatch(rf"(?:set|start|put|make)(?: me)?(?: a| an)? timer (?:for |of )?{_NUM} (second|minute|hour)s?", t):
        return lambda: _timer(t, m)
    if m := re.fullmatch(r"scroll (up|down)(?: a bit| a little| some| more)?", t):
        return lambda: _scroll(t, m.group(1))
    return None


def _known():
    return list(SITES) + names.installed() + list(apps.EASY_APPS) + list(apps.ALIASES)


def _open_the_app(command, name):
    """"Open X app": the installed app. The website only when there is no app, and that is said."""
    local = names.installed() + list(apps.EASY_APPS) + list(apps.ALIASES)
    verdict, found = names.resolve(name, local)
    done_note = lambda chosen: correction.did(command, cannot=f"I did not close {chosen}; close it yourself if you do not want it.", log=False)

    def go(chosen):
        done_note(chosen)
        return apps.open_app(chosen)
    if verdict == "act":
        return go(found)
    if verdict == "ask":
        return names.ask(found, go)
    if name not in SITES:
        return go(name)
    if len(names.installed()) < names.FULL_LIST:  # Windows' app list could not be read: let Windows search look
        searched = apps.windows_search(name)
        if res.of(searched).status == res.OK:
            done_note(name)
            return searched
    done_note(name)
    done = res.of(apps.open_website(SITES[name]))
    if done.status != res.OK:
        return done
    words = f"There is no {name} app on this PC, so I opened the website."
    return res.ok(words, done.checked, say=words)


def _open(command, name):
    """A site or an app by name, matched against what exists. Two close ones: ask."""
    def go(chosen):
        correction.did(command, cannot=f"I did not close {chosen}; close it yourself if you do not want it.", log=False)
        if chosen not in SITES:
            return apps.open_app(chosen)
        done = apps.open_website(SITES[chosen])
        rest = done.split(" Wait a moment")[0]
        return done.with_text(rest) if isinstance(done, res.Result) else rest
    verdict, found = names.resolve(name, _known())
    if verdict == "act":
        return go(found)
    if verdict == "ask":
        return names.ask(found, go)
    return go(name)  # open_app itself refuses a name that is not on Windows' own list
