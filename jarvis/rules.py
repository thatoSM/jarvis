"""The fast engine: "when X happens, do Y". Prepared in advance, no AI when it fires, keys and clicks sent straight to Windows.
"Watch me do this" (watch.py) makes a rule out of your own steps.

Safety, fixed here: input only goes to the one app the rule names, and only while it is in front; never Enter or Delete; never
chat, mail, payment or password windows; alerts only for games, anti-cheat games and torn.com; every rule has a repeat limit and
an expiry, and "stop all rules" ends every one."""
import json
import os
import queue
import re
import sys
import threading
import time
import urllib.request

from . import myrules, config, fastpc, fileguard, gamemode, gpumanager, sight
from . import result as res

LIMIT, EXPIRY = 100, 24 * 3600  # repeats and seconds, unless the rule says less
BLOCKED_KEYS = {"enter", "return", "delete", "del", "backspace"}
# apps and titles where nothing is ever typed or clicked: messages, mail, money, secrets
NEVER = ("whatsapp", "telegram", "discord", "signal", "messenger", "slack", "teams", "outlook", "mail", "gmail", "bank", "banking",
         "paypal", "checkout", "payment", "wallet", "password", "keepass", "bitwarden", "1password", "recycle bin")
ALERT_ONLY = ("torn", "torn.com")
ANTICHEAT = ("easyanticheat", "beservice", "bedaisy", "vgc", "vgtray", "faceitservice", "gameguard", "xigncode")
TRIGGERS = ("timer", "hotkey", "window", "colour", "file", "api", "text", "manual")
ACTIONS = ("alert", "open", "click", "type", "press", "setting")
INPUT = ("click", "type", "press")
# settings a rule may change by itself. Anything that asks first (radios, screen resolution, sleep) is never run by a rule.
SAFE_SETTINGS = (r"(?:set |turn )?(?:the )?volume (?:to |at )?\d{1,3}(?: ?(?:%|percent))?", r"(?:mute|unmute)",
                 r"(?:set |turn )?(?:the )?(?:screen )?brightness (?:to |at )?\d{1,3}(?: ?(?:%|percent))?", r"(?:turn )?(?:on|off) dark mode",
                 r"(?:switch to |use )?(?:balanced|high performance|power saver)(?: power)? (?:plan|mode)", r"play pause", r"(?:next|previous) (?:song|track)")
AREA = (500, 120)  # the piece of screen "the text here" means

_state = {"thread": None, "stop": threading.Event(), "hotkeys": None, "timings": []}
_lock = threading.Lock()


def _file():
    return config.DATA_DIR / "rules.json"


def _read():
    """The rules in the file; [] when there is none; None when it could not be read just now."""
    try:
        return json.loads(_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        return None


def load() -> list:
    return _read() or []


def save(rules):
    """Written beside and swapped in, so nobody ever reads half a file."""
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    new = _file().with_suffix(".tmp")
    new.write_text(json.dumps(rules, indent=1), encoding="utf-8")
    for attempt in range(50):
        try:
            os.replace(new, _file())
            return
        except PermissionError:  # Windows: someone is reading it this very moment
            if attempt == 49:
                raise
            time.sleep(0.01)


def _words(text):
    return set(re.findall(r"[a-z0-9]+(?:\.[a-z]+)?", (text or "").lower()))


def refusal(action: dict, app: str) -> str:
    """Why this action may not be saved, or ""."""
    if action.get("do") not in ACTIONS:
        return "I do not know that action"
    if action["do"] == "setting":
        if not any(re.fullmatch(p, action.get("value", "")) for p in SAFE_SETTINGS):
            return "a rule may only change volume, brightness, dark mode, the power plan or music"
        from . import features
        return "" if features.on("control") else 'turn on PC control first (say "turn on pc control")'
    if action["do"] in ("alert", "open"):
        return "" if action["do"] == "alert" or re.match(r"https?://", action.get("value", "")) else "I only open web addresses from a rule"
    if not app:
        return "a rule that types, presses or clicks must name the one app it may use"
    if _words(app) & set(NEVER) or _words(app) & set(ALERT_ONLY):
        return f"I never send input to {app}"
    if action["do"] == "press" and set(action.get("value", "").lower().split("+")) & BLOCKED_KEYS:
        return "rules never press Enter or Delete"
    if action["do"] == "type" and re.search(r"[\r\n\t]", action.get("value", "")):
        return "rules never press Enter"
    return ""


def _why_not(trigger: dict, actions: list, app: str) -> str:
    if trigger.get("on") not in TRIGGERS:
        return "I do not know that trigger"
    needs = {"timer": ("seconds",), "hotkey": ("keys",), "window": ("title",), "colour": ("at",), "file": ("path",), "api": ("url", "field"),
             "text": ("area",)}.get(trigger["on"], ())
    if any(trigger.get(k) in (None, "", []) for k in needs):
        return "something is missing from the trigger"
    if trigger["on"] == "timer" and not (isinstance(trigger["seconds"], (int, float)) and trigger["seconds"] >= 1):
        return "a timer needs at least one second"
    if not actions:
        return "it has nothing to do"
    for action in actions:
        why = refusal(action, app)
        if why:
            return why
    return ""


def add(trigger: dict, actions: list, app: str = "", name: str = "", repeat: int = LIMIT, hours: float = 24) -> str:
    """"" when saved, else why not."""
    why = _why_not(trigger, actions, app)
    if why:
        return why
    with _lock:
        rules = load()
        taken = {r["name"] for r in rules}
        if not name:
            name = next(f"rule {n}" for n in range(1, len(rules) + 2) if f"rule {n}" not in taken)
        if name in taken:
            return f"there is already a rule called {name}"
        rules.append({"name": name, "app": app.lower(), "trigger": trigger, "do": actions,
                      "left": max(1, min(int(repeat), LIMIT)), "until": time.time() + min(hours * 3600, 7 * EXPIRY)})
        save(rules)
    return ""


def find(name: str):
    """A rule by its name, or by its number: "rule two", "2"."""
    words = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10"}
    wanted = " ".join(words.get(w, w) for w in str(name).lower().split())
    for rule in load():
        if rule["name"].lower() in (wanted, f"rule {wanted}"):
            return rule
    return None


def update(old: str, name: str, app: str, trigger: dict, actions: list) -> str:
    """An edit from the app: checked exactly like a new rule, and it starts a fresh repeat limit and day."""
    why = _why_not(trigger, actions, app)
    if why:
        return why
    with _lock:
        rules = load()
        index = next((i for i, r in enumerate(rules) if r["name"] == old), None)
        if index is None:
            return "that rule is gone"
        name = (name or old).strip()
        if any(r["name"] == name for i, r in enumerate(rules) if i != index):
            return f"there is already a rule called {name}"
        hours = 7 * 24 if trigger["on"] == "manual" else 24
        rules[index] = {"name": name, "app": app.strip().lower(), "trigger": trigger, "do": actions, "left": LIMIT,
                        "until": time.time() + hours * 3600}
        save(rules)
    return ""


def remove(name: str) -> bool:
    with _lock:
        rules = load()
        kept = [r for r in rules if r["name"] != name]
        save(kept)
    return len(kept) != len(rules)


def stop_all() -> int:
    with _lock:
        count = len(load())
        save([])
    return count


def live_rules(now=None, rules=None) -> list:
    now = time.time() if now is None else now
    return [r for r in (load() if rules is None else rules) if r["left"] > 0 and r["until"] > now]


# ---------- Windows ----------
def front():
    """(window title, program name) of the window in front."""
    if sys.platform != "win32":
        return "", ""
    from .usage import front_app
    return sight.foreground_title(), front_app() or ""


def anticheat_running() -> bool:
    import psutil
    return any(a in (p.info["name"] or "").lower() for p in psutil.process_iter(["name"]) for a in ANTICHEAT)


def input_blocked(rule, title, program, game=None, cheat=None) -> str:
    """Checked again immediately before every input."""
    if gamemode.why():
        return "game mode is on"
    if (gpumanager.game_running() if game is None else game):
        return "a game is running"
    if rule["app"] not in program.lower() and rule["app"] not in title.lower():
        return f"{rule['app']} is not the window in front"
    if myrules.never_input(title):
        return "that is on the never list"
    found = _words(title) | _words(program)
    if found & set(ALERT_ONLY):
        return "this is torn.com: alerts only"
    if found & set(NEVER) or sight.is_sensitive(title):
        return "this window is private"
    if myrules.talk_window(title) or myrules.bank_page(title):
        return "this window is for messages or money"
    if cheat if cheat is not None else anticheat_running():
        return "an anti-cheat game is running"
    return ""


def send(action: dict):
    """Straight to Windows (SendInput through pynput)."""
    from pynput import keyboard, mouse
    if myrules.never_input(sight.foreground_title()):
        return
    if action["do"] in ("type", "press"):  # WHY: the hotkey that fired the rule may still be held, and would turn typing into shortcuts
        held = keyboard.Controller()
        for key in (keyboard.Key.ctrl, keyboard.Key.alt, keyboard.Key.shift):
            held.release(key)
    if action["do"] == "type":
        keyboard.Controller().type(action["value"])
    elif action["do"] == "press":
        keys = [getattr(keyboard.Key, {"control": "ctrl", "win": "cmd"}.get(k, k), k) for k in action["value"].lower().split("+")]
        control = keyboard.Controller()
        for key in keys:
            control.press(key)
        for key in reversed(keys):
            control.release(key)
    elif action["do"] == "click":
        pointer = mouse.Controller()
        x, y = action["at"]
        if action.get("rel"):  # recorded clicks are kept relative to the window, so a moved window still works
            left, top = window_origin()
            x, y = x + left, y + top
        pointer.position = (x, y)
        pointer.click(mouse.Button.left)


def window_origin():
    """Top left corner of the window in front."""
    if sys.platform != "win32":
        return 0, 0
    import ctypes
    from ctypes import wintypes
    box = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(ctypes.windll.user32.GetForegroundWindow(), ctypes.byref(box))
    return box.left, box.top


_reader = None


def focus():
    """{"password", "name", "text"} of the box with the cursor, or None. One PowerShell stays running, so it is quick."""
    global _reader
    from . import uia
    if _reader is None:
        _reader = uia.PageReader()
    return _reader.focused()


def holds(condition: dict, colour=None, text=None) -> bool:
    """A step's "only if": the front window, a pixel's colour, or words in an area. False when it cannot be read."""
    if "front" in condition:
        return condition["front"].lower() in front()[0].lower()
    if gamemode.why():
        return False
    if "colour" in condition:
        found = (colour or pixel)(*condition["colour"]["at"])
        return found is not None and all(abs(a - b) <= 40 for a, b in zip(found, condition["colour"]["is"]))
    if "text" in condition:
        return condition["text"]["has"].lower() in ((text or area_text)(condition["text"]["area"]) or "").lower()
    return False


def change_setting(value: str) -> str:
    from . import control
    return str(control.try_local(value) or "Windows would not do that.")


def fire(rule, happened: float, alert, send_input=send, where=front, **check) -> list:
    """Run a rule's chain. `happened` is perf_counter() when the trigger was seen. Returns what was done or why not."""
    done, took = [], None
    password = check.pop("password", None) or (lambda: (focus() or {}).get("password"))
    set_value = check.pop("setting", change_setting)
    met = check.pop("met", holds)
    for action in rule["do"]:
        if action.get("after"):
            time.sleep(min(float(action["after"]), 2.0))
        if action.get("if") and not met(action["if"]):
            done.append("condition not met")
            break
        if action["do"] == "setting":
            why = refusal(action, rule["app"]) or gamemode.why()
            if why:
                alert(f"{rule['name']}: I did not change it, {why}.")
                done.append(f"blocked: {why}")
                break
            alert(set_value(action["value"]))
        elif action["do"] == "alert":
            alert(action.get("value") or f"{rule['name']} happened.")
        elif action["do"] == "open":
            import webbrowser
            webbrowser.open(action["value"])
        else:
            why = refusal(action, rule["app"]) or input_blocked(rule, *where(), **check)  # again: the window may have changed
            if not why and action["do"] == "type" and password() is not False:  # None = cannot tell, so no
                why = "I cannot be sure the box is not a password box"
            replacing = action["do"] == "type" or action["do"] == "press" and fileguard.replaces(action["value"])
            if not why and replacing and fileguard.replace_question(where()[0], "", fastpc.selected):
                why = "it would replace the text selected in your document"
            if why:
                alert(f"{rule['name']}: I did not {action['do']}, {why}.")
                done.append(f"blocked: {why}")
                break  # the rest of the chain depended on this step
            send_input(action)
        if took is None:  # trigger to first action: later steps may wait on purpose
            took = (time.perf_counter() - happened) * 1000
        done.append(action["do"])
    if took is not None:
        _state["timings"] = (_state["timings"] + [took])[-500:]
        _used(rule["name"])
    return done


def _used(name):
    with _lock:
        rules = load()
        for r in rules:
            if r["name"] == name:
                r["left"] -= 1
        save([r for r in rules if r["left"] > 0 and r["until"] > time.time()])


def timings() -> str:
    found = sorted(_state["timings"])
    if not found:
        return "No rule has fired yet."
    return f"Typical {found[len(found) // 2]:.0f} milliseconds, worst five percent {found[int(len(found) * 0.95)]:.0f}."


# ---------- triggers ----------
def pixel(x, y):
    if sys.platform != "win32":
        return None
    import ctypes
    dc = ctypes.windll.user32.GetDC(0)
    value = ctypes.windll.gdi32.GetPixel(dc, int(x), int(y))
    ctypes.windll.user32.ReleaseDC(0, dc)
    return None if value == -1 else (value & 255, value >> 8 & 255, value >> 16 & 255)


def api_value(url, field):
    with urllib.request.urlopen(url, timeout=10) as reply:
        value = json.loads(reply.read(1_000_000))
    for part in field.split("."):
        value = value[int(part)] if isinstance(value, list) else value[part]
    return value


def area_text(area):
    """The words in one piece of the screen (Windows' own OCR, about a second). None in game mode or on private windows."""
    if sys.platform != "win32" or gamemode.why() or sight.is_sensitive(sight.foreground_title()):
        return None
    import io
    from PIL import ImageGrab
    from . import offlinescreen
    x, y, w, h = area
    picture = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True).convert("RGB")
    buf = io.BytesIO()
    picture.resize((picture.width * 2, picture.height * 2)).save(buf, "JPEG", quality=92)  # OCR misses small letters
    return offlinescreen.ocr_jpeg(buf.getvalue())


def seen(trigger: dict, memory: dict, now: float, where=front, colour=pixel, value=api_value, text=None) -> bool:
    """True at the moment the trigger happens (a change, not for as long as it stays true)."""
    kind = trigger["on"]
    if kind == "timer":
        due = memory.setdefault("due", now + trigger["seconds"])
        if now >= due:
            memory["due"] = now + trigger["seconds"]
            return True
        return False
    if kind == "window":
        state = trigger["title"].lower() in where()[0].lower()
    elif kind == "colour":
        if gamemode.why() is not None:
            return False  # no screen pictures in game mode
        state = colour(*trigger["at"])
    elif kind == "text":
        found = (text or area_text)(trigger["area"])
        if found is None:
            return False
        found = " ".join(found.lower().split())
        state = trigger["has"].lower() in found if trigger.get("has") else found
    elif kind == "file":
        try:
            state = os.path.getmtime(trigger["path"])
        except OSError:
            state = None
    elif kind == "api":
        if now < memory.get("next", 0):
            return False
        memory["next"] = now + max(30, trigger.get("every", 60))
        try:
            state = value(trigger["url"], trigger["field"])
        except Exception:
            return False
    else:
        return False
    had, before = "state" in memory, memory.get("state")
    memory["state"] = state
    appeared = kind == "window" or (kind == "text" and bool(trigger.get("has")))  # these fire when it shows up, not when it goes
    return had and state != before and (not appeared or state)


def _fire_later(rule, alert):
    """Off the hotkey thread: a slow step must not hold up the keyboard."""
    threading.Thread(target=fire, args=(rule, time.perf_counter(), alert), daemon=True, name="rule-fire").start()


def _hotkeys(alert):
    from pynput import keyboard
    keys = {}
    for rule in live_rules():
        if rule["trigger"]["on"] == "hotkey":
            def run(rule=rule):
                _fire_later(rule, alert)
            keys[rule["trigger"]["keys"]] = run
    signature = json.dumps([{k: v for k, v in r.items() if k != "left"} for r in live_rules() if r["trigger"]["on"] == "hotkey"], sort_keys=True)
    if _state["hotkeys"] and signature == _state.get("signature"):
        return  # a counted use changes the file, not the keys
    _state["signature"] = signature
    if _state["hotkeys"]:
        _state["hotkeys"].stop()
    _state["hotkeys"] = keyboard.GlobalHotKeys(keys) if keys else None
    if _state["hotkeys"]:
        _state["hotkeys"].start()


def _check(rule, memory, todo):
    try:
        if seen(rule["trigger"], memory.setdefault(f"{rule['name']}|{rule['until']}", {}), time.monotonic()):
            todo.put((rule, time.perf_counter()))
    except Exception as err:
        print(f"({rule['name']} failed: {err})")


def _act(todo, alert, run=fire):
    """Acts on what the watchers saw, one at a time. WHY its own thread: while a rule clicks and saves its count, a colour can
    change and change back, and a watcher that was busy would never see it."""
    while True:
        job = todo.get()
        if job is None:
            return
        rule, happened = job
        if not any(r["name"] == rule["name"] and r["until"] == rule["until"] for r in live_rules()):
            continue  # stopped, deleted or used up since it was seen
        try:
            run(rule, happened, alert)
        except Exception as err:
            print(f"({rule['name']} failed: {err})")


def _text_loop(todo):
    """Reading words takes about a second, so it has its own thread and never slows the other rules."""
    from . import features
    memory = {}
    while features.on("rules"):
        for rule in live_rules():
            if rule["trigger"]["on"] == "text":
                _check(rule, memory, todo)
        _state["stop"].wait(1.0)


def _loop(alert):
    from . import features
    memory, stamp, was_game, cached, last = {}, None, False, [], time.perf_counter()
    todo = queue.Queue()
    threading.Thread(target=_act, args=(todo, alert), daemon=True, name="rules-act").start()
    threading.Thread(target=_text_loop, args=(todo,), daemon=True, name="rules-text").start()
    while features.on("rules"):
        now = time.perf_counter()
        _state["gap"], last = max(_state.get("gap", 0), now - last), now  # the longest the watcher was away
        now_stamp = _file().stat().st_mtime_ns if _file().exists() else None
        found = _read() if now_stamp != stamp else None
        if found is not None:  # only read when the file changed; a failed read keeps what we had and tries again
            stamp, cached = now_stamp, found
            try:
                _hotkeys(alert)
            except Exception as err:
                print(f"(rule hotkeys failed: {err})")
        rules = live_rules(rules=cached)
        for rule in rules:
            if rule["trigger"]["on"] not in ("hotkey", "manual", "text"):
                _check(rule, memory, todo)
        was_game = gamemode.tick(was_game)
        fast = any(r["trigger"]["on"] == "colour" for r in rules)
        _state["stop"].wait(0.02 if fast else 0.2 if rules else 1.0)
    if _state["hotkeys"]:
        _state["hotkeys"].stop()
    _state["hotkeys"] = None
    gamemode.tick(was_game)  # rules switched off: give the graphics card back
    todo.put(None)
    _state["thread"] = None


def start():
    if config.UNDER_TEST or _state["thread"] is not None:
        return
    from .usage import _popup
    _state["thread"] = threading.Thread(target=_loop, args=(_popup,), daemon=True, name="rules")
    _state["thread"].start()


# ---------- what you can say ----------
def _say(maker, text, *more):
    return maker(text, *more, say=text)


def _saved(why, text):
    start()
    if not why:
        from . import appdata
        appdata.use("rules")
    return _say(res.failed, f"I did not save that rule: {why}.", why, "the rule") if why else _say(res.ok, text, "saved the rule")


_UNIT = {"second": 1, "minute": 60, "hour": 3600}


def _every(m):
    seconds = int(m.group(1)) * _UNIT[m.group(2)]
    return _saved(add({"on": "timer", "seconds": seconds}, [{"do": "alert", "value": m.group(3)}]),
                  f"Every {m.group(1)} {m.group(2)}s I will say {m.group(3)}, for 24 hours.")


def _window(m):
    return _saved(add({"on": "window", "title": m.group(1)}, [{"do": "alert", "value": m.group(2)}]),
                  f"When {m.group(1)} is in front I will say {m.group(2)}.")


def _hotkey(m):
    keys = "+".join(f"<{'ctrl' if k == 'control' else k}>" if len(k) > 1 else k for k in m.group(1).split())
    what, value, app = m.group(2), m.group(3), m.group(4)
    value = value.replace(" ", "+").replace("control", "ctrl") if what == "press" else value
    return _saved(add({"on": "hotkey", "keys": keys}, [{"do": what, "value": value}], app), f"That key now does it in {app}, for 24 hours.")


def pointer():
    from pynput import mouse
    x, y = mouse.Controller().position
    return int(x), int(y)


def _keys(spoken: str) -> str:
    return "+".join(f"<{'ctrl' if k == 'control' else k}>" if len(k) > 1 else k for k in spoken.split())


def _colour_here(m):
    at = list(pointer())
    return _saved(add({"on": "colour", "at": at}, [{"do": "alert", "value": m.group(1)}]),
                  f"When the colour under your mouse changes I will say {m.group(1)}.")


def _text_here(m):
    x, y = pointer()
    trigger = {"on": "text", "area": [max(0, x - AREA[0] // 2), max(0, y - AREA[1] // 2), *AREA]}
    if m.group(1):
        trigger["has"] = m.group(1)
    what = f"says {m.group(1)}" if m.group(1) else "changes"
    return _saved(add(trigger, [{"do": "alert", "value": m.group(2)}]), f"When the text around your mouse {what} I will say {m.group(2)}.")


def _setting_key(m):
    return _saved(add({"on": "hotkey", "keys": _keys(m.group(1))}, [{"do": "setting", "value": m.group(2)}]), "That key now does it, for 24 hours.")


def _run_rule(name):
    rule = find(name)
    if rule is None or rule not in live_rules():
        return _say(res.failed, "I have no rule by that name.", "not found", "the rules file")
    told = []
    done = fire(rule, time.perf_counter(), told.append)
    bad = [d for d in done if d.startswith("blocked") or d == "condition not met"]
    if bad:
        return _say(res.failed, " ".join(told) or f"I stopped, a condition of {rule['name']} was not met.", bad[0], "each step")
    return _say(res.ok, " ".join(told) or f"I ran {rule['name']}.", f"sent {len(done)} steps, I did not check what they changed")


def _set_key(m):
    rule = find(m.group(1))
    if rule is None:
        return _say(res.failed, "I have no rule by that name.", "not found", "the rules file")
    why = update(rule["name"], rule["name"], rule["app"], {"on": "hotkey", "keys": _keys(m.group(2))}, rule["do"])
    return _saved(why, f"{rule['name']} now runs when you press {m.group(2)}.")


def _delete(m):
    rule = find(m.group(1))
    if rule is None or not remove(rule["name"]):
        return _say(res.failed, "I have no rule by that name.", "not found", "the rules file")
    return _say(res.ok, f"Deleted {rule['name']}.", "it is gone from the rules file")


def _watch(m):
    from . import watch
    why = watch.start(m.group(1))
    return _say(res.failed, f"I am not watching: {why}.", why, "the app") if why else \
        _say(res.ok, f"Watching {m.group(1)}. Do your steps, then say stop watching.", "the recorder started")


def _stop_watching(m):
    from . import camsight, watch
    if (seeing := camsight.current()) is not None and seeing.watching:
        return seeing.turn_off()  # the same words stop the live camera
    name, why = watch.stop()
    if why:
        return _say(res.failed, f"I saved nothing: {why}.", why, "what was recorded")
    start()
    from . import appdata
    appdata.use("rules")
    return _say(res.ok, f"Saved as {name}. Say run {name}, or set {name} to control alt j.", "saved the rule")


def _game(value):
    gamemode.set_on(value)
    if value:
        line = "Game mode on: no clicks, typing or screen pictures."
    elif gamemode.active():  # never "PC control is back" while it is not
        line = "A game is still running, so clicks, typing and screen pictures stay off until you close it."
    else:
        line = "Game mode off. PC control is back."
    return _say(res.ok, line, "set the switch")


def _list():
    rules = live_rules()
    if not rules:
        return _say(res.ok, "You have no rules.", "the rules file")
    return _say(res.ok, f"{len(rules)} rules: " + "; ".join(f"{r['name']}, on {r['trigger']['on']}" for r in rules[:4]) + ".", "the rules file")


COMMANDS = [
    (r"every (\d+) (second|minute|hour)s? (?:remind me to|say|tell me to) (.+)", _every),
    (r"when (?:the )?(.+?) (?:window )?(?:opens|is in front)(?: then)? (?:say|alert me|tell me) (.+)", _window),
    (r"when i press ((?:(?:control|ctrl|alt|shift) )+\w+) (type|press) (.+?) in (\w[\w ]*)", _hotkey),
    (r"when i press ((?:(?:control|ctrl|alt|shift) )+\w+) ((?:set |turn |switch |use |mute|unmute|volume|brightness|play pause|next |previous ).*)", _setting_key),
    (r"when the colou?r here changes(?: then)? (?:say|alert me|tell me) (.+)", _colour_here),
    (r"when the text here (?:changes|says (.+?))(?: then)? (?:say|alert me|tell me) (.+)", _text_here),
    (r"watch me(?: do this)? in (\w[\w ]*)", _watch),
    (r"stop watching(?: me)?", _stop_watching),
    (r"run (rule \w+|steps \w+)", lambda m: _run_rule(m.group(1))),
    (r"set (rule \w+|steps \w+) to ((?:(?:control|ctrl|alt|shift) )+\w+)", _set_key),
    (r"delete (rule \w+|steps \w+)", _delete),
    (r"stop all (?:the |my )?rules", lambda m: _say(res.ok, f"Stopped all rules ({stop_all()}).", "the file is empty")),
    (r"(?:list|show|what are) (?:my )?rules", lambda m: _list()),
    (r"how fast are (?:my )?rules", lambda m: _say(res.ok, timings(), "measured since start")),
    (r"game mode (on|off)|turn (on|off) game mode", lambda m: _game((m.group(1) or m.group(2)) == "on")),
]


def job(t: str, original: str = ""):
    """Only called while "rules" is on. None = not one of ours."""
    for pattern, run in COMMANDS:
        m = re.fullmatch(pattern, t)
        if m:
            return lambda run=run, m=m: run(m)
    return None


def try_local(t: str, original: str = ""):
    """What "rules" answers, or None."""
    todo = job(t, original)
    return todo() if todo else None

