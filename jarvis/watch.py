""""Watch me do this": your clicks and keys in ONE named app become a rule you can edit (see rules.py).

Safety, fixed here: nothing is kept from a password box, a message, mail, bank, payment or game window, or from a button that
pays, sends or deletes. Any of those, or not being able to tell, throws the whole recording away. Enter and Delete are left out.
The recording stays in data\\rules.json on this PC."""
import queue
import threading
import time

from . import myrules, rules, sight

LIMIT_SECONDS, LIMIT_STEPS = 120, 50
_current = None


class Recorder:
    def __init__(self, app, where=rules.front, focus=rules.focus, origin=rules.window_origin):
        self.app, self.where, self.focus, self.origin = app.strip().lower(), where, focus, origin
        self.steps, self.typed, self.why, self.entered = [], "", "", False
        self.started = time.monotonic()

    def abort(self, why):
        self.steps, self.typed, self.why = [], "", why

    def _flush(self):
        if self.typed:
            self.steps.append({"do": "type", "value": self.typed, "after": 0.3})
            self.typed = ""

    def event(self, kind, value=None):
        """One key or click, checked before it is kept. kind: char, backspace, enter, tab, combo, click."""
        if self.why:
            return
        if time.monotonic() - self.started > LIMIT_SECONDS:
            return self.abort("I watched for two minutes and you did not say stop")
        title, program = self.where()
        if self.app not in program.lower() and self.app not in title.lower():
            return  # another window: not part of these steps
        if (myrules.never_input(title) or myrules.talk_window(title) or myrules.bank_page(title) or sight.is_sensitive(title)
                or rules._words(title) & (set(rules.NEVER) | set(rules.ALERT_ONLY))):
            return self.abort("that window is private")
        box = self.focus()
        if box is None:
            return self.abort("I could not tell whether that was a password box")
        if box.get("password"):
            return self.abort("that was a password box")
        if kind == "char":
            self.typed += value
        elif kind == "backspace":
            self.typed = self.typed[:-1]
        elif kind == "enter":
            self.entered = True
            self._flush()
        elif kind == "tab":
            self._flush()
            self.steps.append({"do": "press", "value": "tab", "after": 0.2})
        elif kind == "combo":
            if set(value.split("+")) & rules.BLOCKED_KEYS:
                return
            self._flush()
            self.steps.append({"do": "press", "value": value, "after": 0.2})
        elif kind == "click":
            name = box.get("name") or ""
            if myrules.asks_for(name) or myrules.payment(name, title):
                return self.abort(f"{name} is a button I never press by myself")
            self._flush()
            left, top = self.origin()
            self.steps.append({"do": "click", "at": [value[0] - left, value[1] - top], "rel": True, "after": 0.4})
        if len(self.steps) > LIMIT_STEPS:
            self.abort("that was more than fifty steps")

    def finish(self):
        """(rule name, "") when saved, else (None, why)."""
        self._flush()
        if self.why:
            return None, self.why
        if not self.steps:
            return None, f"I saw no steps in {self.app}"
        taken = {r["name"] for r in rules.load()}
        name = next(f"steps {n}" for n in range(1, len(taken) + 2) if f"steps {n}" not in taken)
        why = rules.add({"on": "manual"}, self.steps, self.app, name, hours=7 * 24)
        return (None, why) if why else (name, "")


class _Listening:
    """The keyboard and mouse hooks only put events on a queue; a second thread does the checks (a slow hook is removed by Windows)."""

    def __init__(self, recorder):
        from pynput import keyboard, mouse
        self.recorder, self.events, self.held = recorder, queue.Queue(), set()
        self._key = keyboard.Key
        self.keys = keyboard.Listener(on_press=self._press, on_release=self._release)
        self.mouse = mouse.Listener(on_click=self._click)
        self.worker = threading.Thread(target=self._work, daemon=True, name="watch")

    def start(self):
        self.worker.start()
        self.keys.start()
        self.mouse.start()

    def _modifier(self, key):
        name = getattr(key, "name", "")
        for mod in ("ctrl", "alt", "shift", "cmd"):
            if name == mod or name.startswith(mod + "_"):
                return "win" if mod == "cmd" else mod
        return None

    def _press(self, key):
        mod = self._modifier(key)
        if mod:
            self.held.add(mod)
            return
        name = getattr(key, "name", "")
        char = getattr(self.keys.canonical(key), "char", None) if self.held - {"shift"} else getattr(key, "char", None)
        if self.held - {"shift"}:
            what = char or name
            if what:
                self.events.put(("combo", "+".join([m for m in ("ctrl", "alt", "shift", "win") if m in self.held] + [what])))
        elif name == "space":
            self.events.put(("char", " "))
        elif name in ("backspace", "enter", "tab"):
            self.events.put((name, None))
        elif char:
            self.events.put(("char", char))

    def _release(self, key):
        mod = self._modifier(key)
        self.held.discard(mod)

    def _click(self, x, y, button, pressed):
        if not pressed and button.name == "left":
            self.events.put(("click", (int(x), int(y))))

    def _work(self):
        while True:
            event = self.events.get()
            if event is None:
                return
            try:
                self.recorder.event(*event)
            except Exception as err:
                self.recorder.abort(f"something went wrong while watching ({err})")

    def stop(self):
        self.keys.stop()
        self.mouse.stop()
        self.events.put(None)
        self.worker.join(timeout=10)
        if self.worker.is_alive():
            self.recorder.abort("I could not finish checking what I saw")


def start(app, listening=_Listening):
    """"" when watching, else why not."""
    global _current
    if _current is not None:
        return "I am already watching"
    words = rules._words(app)
    if words & set(rules.NEVER) or words & set(rules.ALERT_ONLY):
        return f"I never record {app}"
    if rules.games.input_refusal():
        return "a game is running"
    recorder = Recorder(app)
    recorder.focus()  # start the helper now, not at your first key
    listener = listening(recorder)
    listener.start()
    _current = (recorder, listener)
    return ""


def stop():
    """(rule name, "") or (None, why)."""
    global _current
    if _current is None:
        return None, "I was not watching"
    recorder, listener = _current
    _current = None
    listener.stop()
    name, why = recorder.finish()
    if name and recorder.entered:
        print("(Enter was left out of the recording: rules never press it.)")
    return name, why
