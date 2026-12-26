""""Watch me": you do a job once, and Jarvis saves it as a named skill that pc_steps can run again.

While you work it notes your clicks, keys and typed words, and asks Windows (UI Automation) which window and control each one
went to, plus a few screenshots. All of it stays on this PC in data\\ and no model is used.
NOT recorded: password boxes, secret files (.env, keys), terminals, windows you must never type into, and anything Windows
cannot vouch for. Nothing is recorded outside "watch me" ... "done"."""
import json
import queue
import re
import sys
import threading
import time

from . import config, confirm, fastpc, fileguard, gamemode, myrules, overlay, routines, sight, stopflag
from . import result as res

LIMIT_SECONDS, LIMIT_STEPS, LIMIT_SHOTS, NAME_WORDS = 600, 60, 6, 8
LATE = 0.3  # seconds: a key looked at later than this may have gone to another box than the one we see now
BATCH = 20  # pc.MAX_BATCH
YOU = "you:"  # a step only you can do (a password): the run stops there
SHELL = ("", "program manager", "taskbar", "start", "search", "desktop")
TERMINALS = re.compile(r"powershell|command prompt|cmd\.exe|windows terminal|\bwsl\b|ubuntu|git bash|putty", re.I)
_BROWSER_KINDS = (50003, 50004)  # combo box, edit: in a browser, a "document" may be a page that has not woken up yet
_PANES = (50032, 50033)  # window, pane: a browser that was not asked before answers like this even from a password box
_LOOKS_SECRET = re.compile(r"\b(?:sk-|ghp_|gho_|AIza|AKIA|eyJ)[\w\-.]{8,}|\b(?:\d[ -]?){13,19}\b|(?=\S*\d)(?=\S*[a-z])(?=\S*[A-Z])\S{16,}")
_BROWSERS = re.compile(r"(chrome|edge|firefox|brave|opera)$", re.I)


def app_of(title: str) -> str:
    """"*report.txt - Notepad" -> "Notepad": the part of a title that is the same next time."""
    parts = re.split(r"\s+[-\u2013\u2014]\s+", (title or "").replace("\u200b", "").strip())
    return parts[-1].strip("* ")


def _short(name: str) -> str:
    name = " ".join((name or "").split())
    name = re.sub(r"(?: - \d+ running windows?| pinned)+$", "", name, flags=re.I)
    return name if len(name) <= 60 else name[:60].rsplit(" ", 1)[0]


def private(title: str) -> str:
    """Why nothing at all may be recorded in this window, or ""."""
    if fileguard.secret_title(title):
        return "a secret file"
    if TERMINALS.search(title or ""):
        return "a terminal"
    if (title or "").strip().lower().startswith("jarvis"):
        return "my own window"
    if myrules.never_input(title):
        return "a window I never touch"
    return ""


class Recording:
    """Turns what you did into pc_steps lines. Knows nothing about Windows, so it can be tested anywhere."""

    def __init__(self, name: str = ""):
        self.name, self.started = name, time.monotonic()
        self.steps, self.skipped, self.why = [], set(), ""
        self.app = ""  # the window the last step went to
        self._text, self._box, self._text_app = "", "", ""
        self._last_click = None

    def full(self) -> bool:
        return len(self.steps) >= LIMIT_STEPS or time.monotonic() - self.started > LIMIT_SECONDS

    def _add(self, step: str):
        if not self.full():
            self.steps.append(step)

    def _you(self, what: str):
        if not self.steps or self.steps[-1] != f"{YOU} {what}":
            self._add(f"{YOU} {what}")

    def _window(self, title: str):
        app = app_of(title)
        if app.lower() in SHELL or app == self.app:
            return
        if self.steps:
            self._add(f"wait_window {app}")
        self._add(f"in {app}")
        self.app = app

    def flush(self):
        """The words typed so far become one step."""
        text, self._text = self._text, ""
        if not text.strip():
            return
        if _LOOKS_SECRET.search(text) or routines.SECRET.search(self._box):
            return self._you("type the secret yourself")
        name = _short(self._box).split(":")[0].strip()
        if self._text_app.lower() in SHELL:  # words typed in Start or Windows search: kept aside until Enter or a click
            self._add(f"search {text}")
        elif not name or self._text_app == "Notepad" or "\n" in text:
            self._add(f"window {self._text_app}: {text}")
        else:
            self._add(f"type {name}: {text}")

    def click(self, title: str, name: str, button: str = "left", password: bool = False, at=(0, 0), when: float = 0.0):
        if why := private(title):
            self.flush()
            self.skipped.add(why)
            return
        if myrules.bank_page(title):
            self.why = "that was a bank or payment page"
            return
        before, self._last_click = self._last_click, (at, when)
        if before and button == "left" and abs(before[0][0] - at[0]) < 5 and abs(before[0][1] - at[1]) < 5 and when - before[1] < 0.5:
            self._last_click = None
            if self.steps and self.steps[-1].startswith("click "):  # the second click of a double click
                self.steps[-1] = "doubleclick " + self.steps[-1][6:]
            return  # "open X" from the desktop or taskbar already says it
        self.flush()
        name = _short(name)
        app = app_of(title)
        if password:
            self._window(title)
            return self._you("type the password")
        if app.lower() in SHELL:
            if name and name.lower() not in ("start", "search", "show desktop", "type here to search"):
                self._drop_search()
                self._add(f"open {name}")
                self.app = ""
            return
        self._window(title)
        if not name:
            return self._you("click the button that has no name")
        self._add(f"{'rightclick' if button == 'right' else 'click'} {name}")

    def _drop_search(self):
        while self.steps and (self.steps[-1] == "press win" or self.steps[-1].startswith("search ")):
            self.steps.pop()

    def char(self, title: str, char: str, box=None):
        """box = {"name", "password", "kind"} of what has the cursor, None when Windows could not say."""
        if why := private(title):
            self.flush()
            self.skipped.add(why)
            return
        app = app_of(title)
        if box is None or box.get("password") is not False or box.get("kind") in _PANES or \
                (_BROWSERS.search(app) and box.get("kind") not in _BROWSER_KINDS):
            self._text = ""  # WHY: a password box can look like this for its first letters, so those go too
            self._window(title)
            if box and box.get("password"):
                return self._you("type the password")
            self.skipped.add("typing I could not check was safe")
            return self._you("type that yourself")
        name = box.get("name", "")
        if self._text and (app != self._text_app or name != self._box):
            self.flush()
        if not self._text:
            self._window(title)
            self._box, self._text_app = name, app
        self._text += char

    def key(self, title: str, keys: str):
        if why := private(title):
            self.flush()
            self.skipped.add(why)
            return
        if keys == "backspace" and self._text:
            self._text = self._text[:-1]
            return
        self.flush()
        if keys == "enter" and self.steps and self.steps[-1].startswith("search "):
            words = self.steps[-1][7:].strip()
            self._drop_search()
            self._add(f"open {words}")
            self.app = ""
            return
        if keys != "win":
            self._window(title)
        self._add(f"press {keys}")

    def result(self) -> list:
        self.flush()
        self._drop_search()
        return self.steps


# ---------- what Windows says (replaced in tests) ----------
def window_at(x: int, y: int) -> str:
    if sys.platform != "win32":
        return ""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    hwnd = user32.GetAncestor(user32.WindowFromPoint(wintypes.POINT(int(x), int(y))), 2)  # GA_ROOT
    if user32.GetWindow(hwnd, 4):  # a dialog or menu counts as its owner's
        hwnd = user32.GetWindow(hwnd, 4)
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def look(x=None, y=None):
    """{"name", "password", "kind"} of the control at a point, or of the one with the cursor. None when Windows cannot say."""
    if sys.platform != "win32" or config.UNDER_TEST:
        return None
    try:
        import comtypes
        from ctypes.wintypes import POINT
        comtypes.CoInitialize()
        _ui, automation = fastpc._automation()
        element = automation.GetFocusedElement() if x is None else automation.ElementFromPoint(POINT(int(x), int(y)))
        found = {"name": element.CurrentName or "", "password": bool(element.CurrentIsPassword), "kind": element.CurrentControlType}
        for _ in range(3):  # the point can land on a picture inside the button that carries the name
            if x is None or found["name"] or found["password"]:
                break
            element = automation.ControlViewWalker.GetParentElement(element)
            if not element or element.CurrentControlType in _PANES:
                break
            found["name"] = element.CurrentName or ""
        return found
    except Exception as err:
        print(f"(could not see what that was: {type(err).__name__}: {str(err)[:100]})")
        return None


class Recorder:
    """The keyboard and mouse hooks. They only note what happened; a thread of its own asks Windows about it, in order."""

    def __init__(self, rec: Recording, folder):
        self.rec, self.folder = rec, folder
        self.todo, self.held, self.shots, self._shot_app, self._win_alone = queue.Queue(), set(), 0, None, False
        self._listeners = []

    def start(self):
        from pynput import keyboard, mouse
        self._listeners = [keyboard.Listener(on_press=self.press, on_release=self.release), mouse.Listener(on_click=self.clicked)]
        for listener in self._listeners:
            listener.start()
        self._thread = threading.Thread(target=self._work, daemon=True, name="watch-me")
        self._thread.start()

    def stop(self):
        for listener in self._listeners:
            listener.stop()
        self.todo.put(None)
        self._thread.join(timeout=5)

    def clicked(self, x, y, button, pressed):
        self._win_alone = False
        if pressed and button.name in ("left", "right") and not stopflag.is_acting():
            self.todo.put(("click", time.monotonic(), x, y, button.name))

    @staticmethod
    def _modifier(key):
        name = getattr(key, "name", "")
        for short, starts in (("ctrl", "ctrl"), ("alt", "alt"), ("shift", "shift"), ("win", "cmd")):
            if name.startswith(starts):
                return "altgr" if name == "alt_gr" else short
        return ""

    def press(self, key):
        if stopflag.is_acting():  # my own keys are not your lesson
            return
        if mod := self._modifier(key):
            if mod == "win" and "win" not in self.held:
                self._win_alone = True
            self.held.add(mod)
            return
        self._win_alone = False
        char, name = getattr(key, "char", None), getattr(key, "name", "")
        if char is None and (vk := getattr(key, "vk", None)) and (48 <= vk <= 57 or 65 <= vk <= 90):
            char = chr(vk).lower()
        if name == "space":
            char = " "
        command = self.held & {"ctrl", "alt", "win"}
        altgr = "altgr" in self.held or {"ctrl", "alt"} <= self.held
        if char and char.isprintable() and (not command or altgr):
            return self.todo.put(("char", time.monotonic(), char))
        if char and len(char) == 1 and ord(char) < 27:  # Ctrl+letter arrives as a control code
            char = chr(ord(char) + 96)
        base = (char or "").lower() or {"page_up": "pageup", "page_down": "pagedown"}.get(name, name)
        if base and base not in ("caps_lock", "num_lock", "print_screen", "f9"):  # F9 is how you talk to me
            mods = [m for m in ("win", "ctrl", "alt", "shift") if m in self.held]
            self.todo.put(("key", time.monotonic(), "+".join(mods + [base])))

    def release(self, key):
        mod = self._modifier(key)
        if mod == "win" and self._win_alone and not stopflag.is_acting():
            self.todo.put(("key", time.monotonic(), "win"))
        self._win_alone = False
        self.held.discard(mod)

    def handle(self, event):
        kind, when = event[0], event[1]
        if kind == "click":
            x, y, button = event[2:]
            title, found = window_at(x, y), look(x, y) or {}
            self.rec.click(title, found.get("name", ""), button, bool(found.get("password")), (x, y), when)
        else:
            title = sight.foreground_title()
            if kind == "char":
                box = look() if time.monotonic() - when <= LATE else None
                self.rec.char(title, event[2], box)
            else:
                self.rec.key(title, event[2])
        self.picture(title)

    def picture(self, title: str):
        """One screenshot each time you reach a new window, never of anything private."""
        app = app_of(title)
        if app == self._shot_app or self.shots >= LIMIT_SHOTS or private(title) or gamemode.active():
            return
        if any(s.startswith(YOU) for s in self.rec.steps) or sight.picture_block(title):
            return
        try:
            jpeg = sight.grab_screen()
            self.folder.mkdir(parents=True, exist_ok=True)
            (self.folder / f"shot-{self.shots + 1}.jpg").write_bytes(jpeg[0] if isinstance(jpeg, tuple) else jpeg)
            self.shots, self._shot_app = self.shots + 1, app
        except Exception as err:
            print(f"(no screenshot: {type(err).__name__})")

    def _work(self):
        look()  # wakes a browser up, so that its first real answer is a good one
        while (event := self.todo.get()) is not None:
            try:
                self.handle(event)
            except Exception as err:
                self.rec.why = f"the recorder broke ({type(err).__name__})"
            if self.rec.full():
                break


# ---------- the saved skills ----------
def _file():
    return config.DATA_DIR / "skills.json"


def load() -> dict:
    try:
        return json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(skills):
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _file().write_text(json.dumps(skills, indent=2), encoding="utf-8")


def plain_name(name: str) -> str:
    name = " ".join(re.sub(r"[^a-z0-9' ]", " ", (name or "").lower()).split())
    name = re.sub(r"^(?:call|name|save) (?:it|this|that)(?: as)? ", "", name)
    return re.sub(r"^(?:the|my|a) ", "", name)


def sentence(steps) -> str:
    """The steps as you would say them, short enough to hear."""
    words = []
    for step in steps:
        kind, _, rest = step.partition(" ")
        if kind in ("in", "wait_window"):
            continue
        if kind == "window" or kind == "type":
            name, _, text = rest.partition(": ")
            words.append(f"type '{text[:30]}' in {name}")
        elif step.startswith(YOU):
            words.append(f"stop for you to {step[len(YOU):].strip()}")
        else:
            words.append(f"{kind} {rest}")
    more = f", and {len(words) - 6} more steps" if len(words) > 6 else ""
    return ", ".join(words[:6]) + more


_state = {"recorder": None, "unnamed": None, "rest": None}


def _say(maker, text, *more):
    return maker(text, *more, say=text)


def recording() -> bool:
    return _state["recorder"] is not None


def start(name: str = ""):
    if recording():
        return _say(res.failed, "I am already watching. Say done when you have finished.", "already watching")
    if why := ("it only works on your PC" if sys.platform != "win32" else gamemode.why() or ("PC control is off" if not config.PC_CONTROL else "")):
        return _say(res.failed, f"I cannot watch you: {why}.", "not_possible")
    rec = Recording(plain_name(name))
    folder = config.DATA_DIR / "skills" / time.strftime("%Y%m%d-%H%M%S")
    recorder = Recorder(rec, folder)
    try:
        recorder.start()
    except Exception as err:
        return _say(res.failed, f"I cannot watch the mouse and keyboard here ({type(err).__name__}).", "not_possible")
    _state.update(recorder=recorder, unnamed=None, rest=None)
    overlay.banner("Watching you. Say done when finished.")
    return _say(res.ok, "I'm watching. Do the job, then say done. I don't record passwords or key files.", "the recorder started")


def cancel():
    recorder, _state["recorder"], _state["unnamed"] = _state["recorder"], None, None
    if recorder:
        recorder.stop()
    overlay.clear()
    return _say(res.ok, "Okay, I saved nothing.", "nothing was written")


def done():
    recorder, _state["recorder"] = _state["recorder"], None
    recorder.stop()
    overlay.clear()
    rec = recorder.rec
    steps = rec.result()
    if rec.why or not any(not s.startswith((YOU, "in ", "wait_window ")) for s in steps):
        why = rec.why or ("I only saw " + ", ".join(sorted(rec.skipped)) if rec.skipped else "I saw no steps")
        return _say(res.failed, f"I saved nothing: {why}.", "not_saved")
    skill = {"steps": steps, "pictures": recorder.folder.name, "made": time.strftime("%Y-%m-%d %H:%M")}
    left_out = f" I left out {', '.join(sorted(rec.skipped))}." if rec.skipped else ""
    if not rec.name:
        _state["unnamed"] = skill
        return _say(res.asked, f"I saw this: {sentence(steps)}.{left_out} What should I call it?")
    return _keep(rec.name, skill, left_out)


def _keep(name: str, skill: dict, left_out: str = ""):
    _state["unnamed"] = None
    skills = load()
    skills[name] = skill
    save(skills)
    return _say(res.ok, f"Saved '{name}': {sentence(skill['steps'])}.{left_out} Say run {name} to do it.", "saved the file")


def _batches(steps):
    """pc_steps takes 20 lines and forgets the window between calls, so each batch names it again."""
    at, window = 0, ""
    while at < len(steps):
        head = [window] if window and not steps[at].startswith(("in ", "open ", "wait_window ")) else []
        batch = steps[at:at + BATCH - len(head)]
        at += len(batch)
        window = next((s for s in reversed(batch) if s.startswith("in ")), window)
        yield head + batch


def _perform(name: str, steps: list):
    from .tools import pc
    mine = next((i for i, s in enumerate(steps) if s.startswith(YOU)), len(steps))
    now, later = steps[:mine], steps[mine + 1:]
    if now and now[0].startswith("in "):  # it was open when you showed me; open it if it is not now
        app = now[0][3:]
        from . import winfocus
        if sys.platform == "win32" and not any(app.lower() in t.lower() for _h, t in winfocus.windows()):
            now = [f"open {app}", f"wait_window {app}", *now]
    for batch in _batches(now):
        outcome = res.of(pc.pc_steps(batch))
        if outcome.status != res.OK:
            why = getattr(outcome, "say", "") or str(outcome).split(" Screen now")[0][:300]
            return res.partial(f"{name} did not finish. {outcome}", "stopped_early", say=f"I could not finish {name}. {why}")
    if mine < len(steps):
        what = steps[mine][len(YOU):].strip()
        _state["rest"] = (name, later) if later else None
        after = ", then say carry on" if later else ""
        return _say(res.partial, f"Your turn: {what}{after}.", "your_turn")
    _state["rest"] = None
    return _say(res.ok, f"Done: {name}.", "each step was sent")


def run(name: str):
    skill = load().get(plain_name(name))
    if skill is None:
        return _say(res.failed, f"I have no skill called {name}.", "not found", "skills file")
    if recording():
        return _say(res.refused, "I am watching you, so I will not run anything. Say done first.", "not_allowed")
    return _perform(plain_name(name), skill["steps"])


def carry_on():
    name, steps = _state["rest"]
    _state["rest"] = None
    return _perform(name, steps)


def forget(name: str):
    skills = load()
    if skills.pop(plain_name(name), None) is None:
        return _say(res.failed, f"I have no skill called {name}.", "not found", "skills file")
    save(skills)
    return _say(res.ok, f"I forgot {name}.", "saved the file")


def known() -> str:
    skills = load()
    if not skills:
        return ""
    return "\n".join(f"- {name}: {sentence(skill['steps'])}" for name, skill in skills.items())


def job(t: str, original: str = ""):
    """A function that does what `t` says, or None. `t` is the cleaned, lower-case command."""
    t = " ".join((t or "").split())
    if recording():
        if re.fullmatch(r"(?:(?:ok|okay) )?(?:i(?:'m| am) )?(?:done|finished)(?: now| watching)?|that(?:'s| is) it|stop (?:watching|recording)(?: me)?", t):
            return done
        if re.fullmatch(r"(?:forget|cancel) (?:it|that|watching|recording)|never ?mind|don't save(?: it| that)?", t):
            return cancel
    if _state["unnamed"]:
        if re.fullmatch(r"(?:forget|cancel) (?:it|that)|never ?mind|cancel|don't save(?: it| that)?|nothing", t):
            return cancel
        if (name := plain_name(t)) and len(name.split()) <= NAME_WORDS and not name.startswith(("what ", "open ", "run ")) \
                and name not in ("goodbye", "bye", "thank you", "thanks", "stop", "yes", "no"):
            return lambda: _keep(name, _state["unnamed"])
    if m := re.fullmatch(r"watch me(?: (.+))?", t):
        rest = m.group(1) or ""
        if rest.startswith(("in ", "do this in ")):
            return None  # the fast rules' own recorder
        rest = re.sub(r"^(?:and )?(?:(?:call|name) (?:it|this) |do )", "", rest)
        return lambda: start("" if rest in ("this", "it", "that", "once", "something") else rest)
    if _state["rest"] and re.fullmatch(r"(?:carry on|continue|go on)(?: now)?", t):
        return carry_on
    if re.fullmatch(r"(?:list|show|what are)(?: me)?(?: my| your| the)? skills|what skills do you (?:know|have)", t):
        return lambda: _say(res.ok, "Your skills: " + (", ".join(load()) or "none yet") + ".", "the skills file")
    if m := re.fullmatch(r"(?:forget|delete|remove) (?:the |my )?skill (.+)|(?:forget|delete|remove) (?:the |my )?(.+) skill", t):
        name = plain_name(m.group(1) or m.group(2))
        return (lambda: forget(name)) if name in load() else None
    skills = load()
    if skills:
        asked = re.sub(r"^(?:run|do|start) ", "", t)
        for name in (asked, re.sub(r" skill$", "", asked)):
            if plain_name(name) in skills:
                return lambda name=name: run(name)
    return None
