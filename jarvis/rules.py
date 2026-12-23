"""The fast engine: "when X happens, do Y". Prepared in advance, no AI when it fires, keys and clicks sent straight to Windows.

Safety, fixed here: input only goes to the one app the rule names, and only while it is in front; never Enter or Delete; never
chat, mail, payment or password windows; alerts only for games, anti-cheat games and torn.com; every rule has a repeat limit and
an expiry, and "stop all rules" ends every one."""
import json
import os
import re
import sys
import threading
import time
import urllib.request

from . import myrules, config, gamemode, gpumanager, sight
from . import result as res

LIMIT, EXPIRY = 100, 24 * 3600  # repeats and seconds, unless the rule says less
BLOCKED_KEYS = {"enter", "return", "delete", "del", "backspace"}
# apps and titles where nothing is ever typed or clicked: messages, mail, money, secrets
NEVER = ("whatsapp", "telegram", "discord", "signal", "messenger", "slack", "teams", "outlook", "mail", "gmail", "bank", "banking",
         "paypal", "checkout", "payment", "wallet", "password", "keepass", "bitwarden", "1password", "recycle bin")
ALERT_ONLY = ("torn", "torn.com")
ANTICHEAT = ("easyanticheat", "beservice", "bedaisy", "vgc", "vgtray", "faceitservice", "gameguard", "xigncode")
TRIGGERS = ("timer", "hotkey", "window", "colour", "file", "api")
ACTIONS = ("alert", "open", "click", "type", "press")

_state = {"thread": None, "stop": threading.Event(), "hotkeys": None, "timings": []}
_lock = threading.Lock()


def _file():
    return config.DATA_DIR / "rules.json"


def load() -> list:
    try:
        return json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def save(rules):
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _file().write_text(json.dumps(rules, indent=1), encoding="utf-8")


def _words(text):
    return set(re.findall(r"[a-z0-9]+(?:\.[a-z]+)?", (text or "").lower()))


def refusal(action: dict, app: str) -> str:
    """Why this action may not be saved, or ""."""
    if action.get("do") not in ACTIONS:
        return "I do not know that action"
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


def add(trigger: dict, actions: list, app: str = "", name: str = "", repeat: int = LIMIT, hours: float = 24) -> str:
    """"" when saved, else why not."""
    if trigger.get("on") not in TRIGGERS:
        return "I do not know that trigger"
    for action in actions:
        why = refusal(action, app)
        if why:
            return why
    with _lock:
        rules = load()
        rules.append({"name": name or f"rule {len(rules) + 1}", "app": app.lower(), "trigger": trigger, "do": actions,
                      "left": max(1, min(int(repeat), LIMIT)), "until": time.time() + min(hours * 3600, 7 * EXPIRY)})
        save(rules)
    return ""


def stop_all() -> int:
    with _lock:
        count = len(load())
        save([])
    return count


def live_rules(now=None) -> list:
    now = time.time() if now is None else now
    return [r for r in load() if r["left"] > 0 and r["until"] > now]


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
    if cheat if cheat is not None else anticheat_running():
        return "an anti-cheat game is running"
    return ""


def send(action: dict):
    """Straight to Windows (SendInput through pynput)."""
    from pynput import keyboard, mouse
    if myrules.never_input(sight.foreground_title()):
        return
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
        pointer.position = tuple(action["at"])
        pointer.click(mouse.Button.left)


def fire(rule, happened: float, alert, send_input=send, where=front, **check) -> list:
    """Run a rule's chain. `happened` is perf_counter() when the trigger was seen. Returns what was done or why not."""
    done = []
    for action in rule["do"]:
        if action["do"] == "alert":
            alert(action.get("value") or f"{rule['name']} happened.")
        elif action["do"] == "open":
            import webbrowser
            webbrowser.open(action["value"])
        else:
            why = refusal(action, rule["app"]) or input_blocked(rule, *where(), **check)  # again: the window may have changed
            if why:
                alert(f"{rule['name']}: I did not {action['do']}, {why}.")
                done.append(f"blocked: {why}")
                break  # the rest of the chain depended on this step
            send_input(action)
        done.append(action["do"])
    _state["timings"] = (_state["timings"] + [(time.perf_counter() - happened) * 1000])[-500:]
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


def seen(trigger: dict, memory: dict, now: float, where=front, colour=pixel, value=api_value) -> bool:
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
        if game := (gamemode.why() is not None):
            return not game  # no screen pictures in game mode
        state = colour(*trigger["at"])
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
    return had and state != before and (kind != "window" or state)


def _hotkeys(alert):
    from pynput import keyboard
    keys = {}
    for rule in live_rules():
        if rule["trigger"]["on"] == "hotkey":
            def run(rule=rule):
                fire(rule, time.perf_counter(), alert)
            keys[rule["trigger"]["keys"]] = run
    if _state["hotkeys"]:
        _state["hotkeys"].stop()
    _state["hotkeys"] = keyboard.GlobalHotKeys(keys) if keys else None
    if _state["hotkeys"]:
        _state["hotkeys"].start()


def _loop(alert):
    from . import features
    memory, stamp = {}, None
    while features.on("rules"):
        rules = live_rules()
        now_stamp = _file().stat().st_mtime if _file().exists() else None
        if now_stamp != stamp:
            stamp = now_stamp
            try:
                _hotkeys(alert)
            except Exception as err:
                print(f"(rule hotkeys failed: {err})")
        for rule in rules:
            try:
                if rule["trigger"]["on"] != "hotkey" and seen(rule["trigger"], memory.setdefault(rule["name"], {}), time.monotonic()):
                    fire(rule, time.perf_counter(), alert)
            except Exception as err:
                print(f"({rule['name']} failed: {err})")
        gamemode.active()
        fast = any(r["trigger"]["on"] == "colour" for r in rules)
        _state["stop"].wait(0.02 if fast else 0.2 if rules else 1.0)
    if _state["hotkeys"]:
        _state["hotkeys"].stop()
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


def _game(value):
    gamemode.set_on(value)
    return _say(res.ok, "Game mode on: no clicks, typing or screen pictures." if value else "Game mode off. PC control is back.", "set the switch")


def _list():
    rules = live_rules()
    if not rules:
        return _say(res.ok, "You have no rules.", "the rules file")
    return _say(res.ok, f"{len(rules)} rules: " + "; ".join(f"{r['name']}, on {r['trigger']['on']}" for r in rules[:4]) + ".", "the rules file")


COMMANDS = [
    (r"every (\d+) (second|minute|hour)s? (?:remind me to|say|tell me to) (.+)", _every),
    (r"when (?:the )?(.+?) (?:window )?(?:opens|is in front)(?: then)? (?:say|alert me|tell me) (.+)", _window),
    (r"when i press ((?:(?:control|ctrl|alt|shift) )+\w+) (type|press) (.+?) in (\w[\w ]*)", _hotkey),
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

