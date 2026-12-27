"""Voice typing, on command only. "type this: ..." types once; "start voice typing" types what you say until "stop typing", with a
small sign on screen. Never into a password field or a private window, and it never presses Enter."""
import re
import subprocess
import sys
import time

from . import myrules, config, fastpc, fileguard, games, health, sight, uia
from . import result as res
from .winproc import NO_WINDOW

IDLE = 120.0  # it switches itself off after two quiet minutes
_mode = {"on": False, "at": 0.0, "sign": None}
_SIGN = ("import tkinter as t\nw=t.Tk();w.overrideredirect(True);w.attributes('-topmost',True)\n"
         "t.Label(w,text='VOICE TYPING  (say: stop typing)',bg='#8fe3ee',fg='#0b1214',font=('Segoe UI',12,'bold'),padx=14,pady=6).pack()\n"
         "w.geometry('+20+20');w.after(1800000,w.destroy);w.mainloop()")


def _say(maker, text, *more):
    return maker(text, *more, say=text)


def refusal():
    """Why nothing may be typed right now, or ""."""
    if games.input_refusal():
        return "a game is running"
    if health.screen_locked():
        return "the screen is locked"
    if health.window_is_elevated():
        return "that window needs administrator rights"
    why = myrules.never_input(sight.foreground_title()) or sight.is_sensitive(sight.foreground_title())
    if why:
        return why
    box = uia.focused()
    if box is None or box.get("password", False) is None:
        return "I cannot tell which box has the cursor"
    if box.get("password"):
        return "that is a password field"
    if fileguard.replace_question(sight.foreground_title(), "", fastpc.selected):
        return "typing would replace the text selected in your document"
    return ""


def send(text):
    if myrules.never_input(sight.foreground_title()):
        return
    from pynput.keyboard import Controller
    Controller().type(text)


def clean(text):
    return re.sub(r"[\r\n\t]+", " ", text).strip()  # never an Enter, never a Tab


def type_text(text, said="Typed."):
    text = clean(text)
    why = refusal()
    if why:
        return _say(res.refused, f"I typed nothing: {why}.", "not_allowed")
    send(text + " ")
    return _say(res.unconfirmed, said, "not read back", "nothing")


def _sign(show):
    if _mode["sign"] is not None:
        _mode["sign"].terminate()
        _mode["sign"] = None
    if show and not config.UNDER_TEST:
        _mode["sign"] = subprocess.Popen([sys.executable, "-c", _SIGN], creationflags=NO_WINDOW)


def stop(text="Voice typing off."):
    _mode["on"] = False
    _sign(False)
    return _say(res.ok, text, "switched off")


def _start():
    _mode.update(on=True, at=time.monotonic())
    _sign(True)
    return _say(res.ok, "Voice typing on. Say stop typing to end.", "switched on")


def _dictate(original):
    _mode["at"] = time.monotonic()
    return type_text(re.sub(r"^\W*(?:hey )?jarvis\W+", "", original, flags=re.I))


def job(t: str, original: str = ""):
    if _mode["on"]:
        if time.monotonic() - _mode["at"] > IDLE:
            stop()
        elif re.fullmatch(r"(?:stop|end|finish)(?: voice)? typing|stop", t):
            return stop
        else:
            return lambda: _dictate(original)
    if re.fullmatch(r"(?:start|turn on)(?: voice)? typing(?: mode)?|start dictation", t):
        return _start
    # WHY the lookahead: "type this in Notepad: ..." names a place, so the model handles it and reads the box back
    m = re.search(r"(?:^|\b)type this(?!\s+(?:in|into|on|to)\b)\W+(.+)$", original.strip(), re.I | re.S)
    if m and t.startswith("type this"):
        return lambda: type_text(m.group(1), "I sent the words, but I can't check that they arrived.")
    return None


def try_local(t: str, original: str = ""):
    todo = job(t, original)
    return todo() if todo else None
