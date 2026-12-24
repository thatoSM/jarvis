"""The browser agent's on/off switch ("turn off browser agent"), its spoken commands and its quiet background loop."""
import datetime
import re
import threading
import time

from .. import config, features, sight, status
from .. import result as res
from . import engine, overnight, proactive, watchme

_stop = threading.Event()
_thread = None


def _start_watching(name):
    why = watchme.start(name)
    if why:
        return res.failed(f"I am not watching: {why}.", why, say=f"I am not watching: {why}.")
    words = "Watching. Do your steps in my browser window, then say done."
    return res.ok(words, "the recorder started", say=words)


def _done():
    name, note = watchme.stop()
    if not name:
        return res.failed(f"I saved nothing: {note}.", "not_saved", say=f"I saved nothing: {note}.")
    words = f"Saved. Say {name} and I will do it. {note}".strip()
    return res.ok(words, "the script file", say=words)


def _report():
    line = overnight.state().get("line") or "I had nothing to retry overnight."
    return res.ok(line, "the overnight file", say=line)


def _offers(off):
    proactive.mute(off)
    words = "No more offers." if off else "I may offer help again."
    return res.ok(words, "saved", say=words)


def job(t: str, original: str = ""):
    """A function that does what `t` says, or None."""
    text = " ".join((t or "").lower().split()).strip(" .!?")
    if found := re.fullmatch(r"watch(?: me| this)?(?: (?:and )?(?:call|name) (?:it|this) (.+))?", text):
        return lambda: _start_watching(found[1] or "")
    if watchme.watching() and re.fullmatch(r"(?:i(?:'m| am) )?done|that(?:'s| is) it|stop watching(?: me)?", text):
        return _done
    if re.fullmatch(r"(?:(?:give me |what(?:'s| is) )(?:the |your )?)?(?:overnight|morning) report", text):
        return _report
    if re.fullmatch(r"(?:stop offering(?: help| things)?|no (?:more )?offers)", text):
        return lambda: _offers(True)
    if re.fullmatch(r"(?:offer(?: help)? again|turn on offers)", text):
        return lambda: _offers(False)
    return None


def _popup(text):
    from .. import usage
    usage._popup(text)


def _loop():
    offers = proactive.Offers()
    while not _stop.wait(3):
        try:
            if proactive.gaming():
                continue  # nothing at all during a game
            now = datetime.datetime.now()
            if line := overnight.morning_report(now):
                _popup(line)
            if overnight.due(now):
                overnight.run(now)
            elif not proactive.muted() and (offer := offers.look(sight.foreground_title(), time.monotonic(), status.busy())):
                _popup(offer)
        except Exception as err:
            print(f"(browser background: {type(err).__name__}: {err})")


def start():
    global _thread
    if config.UNDER_TEST or not features.on("agent") or (_thread and _thread.is_alive()):
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, daemon=True, name="browser-background")
    _thread.start()


def shutdown():
    _stop.set()
    watchme.abandon()
    engine.shutdown()
