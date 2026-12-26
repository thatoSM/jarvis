"""Control the PC: sound, screen, network and Windows. Every change reads the old value, changes it, reads it back and offers
undo. Official Windows methods only; where there is no safe one, the right Settings page is opened and said so. Anything
that cuts sound or internet, changes the resolution or puts the PC to sleep asks first.
Never touched: antivirus, firewall, passwords, accounts, BIOS, drivers, encryption, Windows Update."""
import re
import threading

from . import confirm, winapi
from . import result as res

KEEP_SECONDS = 15
PAGES = {"night light": "ms-settings:nightlight", "do not disturb": "ms-settings:notifications", "flight mode": "ms-settings:network-airplanemode",
         "airplane mode": "ms-settings:network-airplanemode", "speakers": "ms-settings:sound", "microphone": "ms-settings:sound",
         "startup apps": "ms-settings:startupapps", "default apps": "ms-settings:defaultapps", "printers": "ms-settings:printers",
         "clipboard": "ms-settings:clipboard", "display": "ms-settings:display", "bluetooth": "ms-settings:bluetooth",
         "wi-fi": "ms-settings:network-wifi", "wifi": "ms-settings:network-wifi", "power": "ms-settings:powersleep"}

_undo = []  # [(what, function that puts it back)]
_revert = {"timer": None, "undo": None}


def windows():
    return winapi


def _say(maker, text, *more):
    return maker(text, *more, say=text)


def change(what, read, write, wanted, show=str, close=None):
    """Old value, change, new value. "Done" is only said when the new value really is the wanted one."""
    old = read()
    if old is None:
        return _say(res.failed, f"I cannot read the {what} on this PC, so I changed nothing.", "cannot be read", what)
    same = close or (lambda a, b: a == b)
    if same(old, wanted):
        return _say(res.ok, f"The {what} is already {show(old)}.", f"read the {what}")
    write(wanted)
    new = read()
    if new is None or not same(new, wanted):
        return _say(res.failed, f"I tried, but the {what} is {show(new) if new is not None else 'unreadable'}, not {show(wanted)}.",
                    "the read-back does not match", what)
    _undo.append((what, lambda: (write(old), read())[1]))
    return _say(res.ok, f"The {what} is now {show(new)}, it was {show(old)}. Say undo that to put it back.", f"read the {what} back")


def _near(a, b):
    return abs(a - b) <= 2


def _percent(v):
    return f"{v}%"


def _on(v):
    return "on" if v else "off"


def volume(level):
    w = windows()
    return change("volume", w.get_volume, w.set_volume, max(0, min(100, level)), _percent, _near)


def mute(on):
    w = windows()
    if on and not confirm.ask("Mute all sound?"):
        return _say(res.refused, "I left the sound on.", "user_no")
    return change("mute", w.get_mute, w.set_mute, on, _on)


def app_volume(app, level):
    w = windows()
    if w.get_app_volume(app) is None:
        return _say(res.failed, f"{app} is not playing any sound, so there is nothing to change.", "no sound session", app)
    return change(f"volume of {app}", lambda: w.get_app_volume(app), lambda v: w.set_app_volume(app, v), max(0, min(100, level)), _percent, _near)


def brightness(level):
    w = windows()
    if w.get_brightness() is None:
        return open_page("display", "Your screen does not let Windows set its brightness")
    return change("brightness", w.get_brightness, w.set_brightness, max(0, min(100, level)), _percent, _near)


def dark_mode(on):
    w = windows()
    return change("dark mode", w.get_dark, w.set_dark, on, _on)


def power_plan(name):
    w = windows()
    plans = w.power_plans()  # {lower name: id}
    wanted = next((i for n, i in plans.items() if name in n), None)
    if wanted is None:
        return _say(res.failed, f"There is no {name} power plan. You have {', '.join(plans) or 'none I can read'}.", "no such plan", "power plans")
    names = {i: n for n, i in plans.items()}
    return change("power plan", w.active_plan, w.set_plan, wanted, lambda i: names.get(i, "unknown"))


def refresh_rate(hz=None, size=None):
    """Resolution or refresh rate. Asks first; goes back after 15 s unless you say "keep it"."""
    w = windows()
    old = w.get_mode()  # (width, height, hz)
    if old is None:
        return _say(res.failed, "I cannot read the screen mode, so I changed nothing.", "cannot be read", "screen mode")
    wanted = (size[0], size[1], old[2]) if size else (old[0], old[1], hz)
    if wanted not in w.modes():
        return _say(res.failed, "Your screen does not offer that mode, so I changed nothing.", "not offered", "screen modes")
    show = "{0[0]} by {0[1]} at {0[2]} hertz".format
    if not confirm.ask(f"Change the screen to {show(wanted)}?"):
        return _say(res.refused, "I left the screen alone.", "user_no")
    done = change("screen mode", w.get_mode, w.set_mode, wanted, show)
    if done.status == res.OK and _undo:
        _revert["undo"] = _undo[-1][1]
        _revert["timer"] = threading.Timer(KEEP_SECONDS, lambda: w.set_mode(old))
        _revert["timer"].daemon = True
        _revert["timer"].start()
        return _say(res.ok, f"The screen is now {show(wanted)}. Say keep it within {KEEP_SECONDS} seconds or I put it back.", "read the mode back")
    return done


def keep():
    timer, _revert["timer"] = _revert["timer"], None
    if timer is None or not timer.is_alive():
        return None
    timer.cancel()
    return _say(res.ok, "Kept.", "cancelled the timer")


def undo():
    if not _undo:
        return None
    what, back = _undo.pop()
    keep()
    now = back()
    return _say(res.ok, f"Put the {what} back.", f"read the {what} back") if now is not None else \
        _say(res.unconfirmed, f"I tried to put the {what} back but cannot read it.", "cannot be read", what)


def radio(kind, on):
    w = windows()
    label = {"wifi": "Wi-Fi", "bluetooth": "Bluetooth"}[kind]
    if w.get_radio(kind) is None:
        return open_page(kind, f"Windows would not let me switch {label}")
    if not on and not confirm.ask(f"Turn {label} off? " + ("That cuts the internet." if kind == "wifi" else "Bluetooth devices will disconnect.")):
        return _say(res.refused, f"I left {label} on.", "user_no")
    return change(label, lambda: w.get_radio(kind), lambda v: w.set_radio(kind, v), on, _on)


def connect(name):
    w = windows()
    saved = w.saved_networks()
    match = next((n for n in saved if n.lower() == name), None) or next((n for n in saved if name in n.lower()), None)
    if match is None:
        return _say(res.failed, f"I have no saved network called {name}.", "not saved", "saved networks")
    old = w.current_network()
    if old == match:
        return _say(res.ok, f"You are already on {match}.", "read the network")
    if not confirm.ask(f"Leave {old or 'no network'} and connect to {match}?"):
        return _say(res.refused, "I stayed on the current network.", "user_no")
    w.connect(match)
    if w.current_network(wait=8) != match:
        return _say(res.failed, f"I asked Windows to join {match}, but it is not connected.", "not connected", "network")
    if old:
        _undo.append(("network", lambda: (w.connect(old), w.current_network(wait=8))[1]))
    return _say(res.ok, f"Connected to {match}.", "read the network back")


def sleep():
    if not confirm.ask("Put the PC to sleep?"):
        return _say(res.refused, "I left the PC awake.", "user_no")
    windows().sleep()
    return _say(res.unconfirmed, "Going to sleep.", "cannot be checked once asleep", "nothing")


def lock():
    ok = windows().lock()
    return _say(res.ok, "Locked.", "Windows accepted the lock") if ok else _say(res.failed, "Windows did not lock the PC.", "refused", "lock")


def media(key):
    windows().media_key(key)
    return _say(res.unconfirmed, {"play": "Pressed play or pause.", "next": "Pressed next.", "previous": "Pressed previous."}[key],
                "a media key cannot be read back", "nothing")


def project(mode):
    if not confirm.ask(f"Switch the screens to {mode}?"):
        return _say(res.refused, "I left the screens alone.", "user_no")
    windows().project(mode)
    return _say(res.unconfirmed, f"Asked Windows for {mode}.", "cannot be read back", "nothing")


def open_page(name, why=""):
    windows().open_uri(PAGES[name])
    if why:  # you asked for the page itself
        return _say(res.ok, f"Opened the {name} page.", "Windows took the command")
    # WHY None: an opened page is not the change you asked for. The words go on to the model, which flips the switch on screen.
    return None


# ---------- what you can say ----------
_SWITCH = r"(on|off)"
_N = r"(\d{1,4})(?: ?(?:%|percent))?"


def _state(m, first=1, second=2):
    return (m.group(first) or m.group(second)) == "on"


COMMANDS = [
    (rf"(?:set |turn )?(?:the )?volume (?:to |at )?{_N}", lambda m: volume(int(m.group(1)))),
    (rf"(mute|unmute)(?: the)?(?: sound| volume| pc| computer)?", lambda m: mute(m.group(1) == "mute")),
    (rf"(?:set |turn )?(?:the )?volume of (\w[\w ]*?) (?:to |at )?{_N}", lambda m: app_volume(m.group(1), int(m.group(2)))),
    (rf"(?:set |turn )?(?:the )?(?:screen )?brightness (?:to |at )?{_N}", lambda m: brightness(int(m.group(1)))),
    (rf"(?:turn )?{_SWITCH} dark mode|(?:turn )?dark mode {_SWITCH}", lambda m: dark_mode(_state(m))),
    (r"(?:switch to |use )?(?:the )?(balanced|high performance|power saver)(?: power)? (?:plan|mode)", lambda m: power_plan(m.group(1))),
    (r"(?:set )?(?:the )?refresh rate (?:to )?(\d{2,3})(?: ?hz| hertz)?", lambda m: refresh_rate(hz=int(m.group(1)))),
    (r"(?:set )?(?:the )?resolution (?:to )?(\d{3,4}) (?:by|x) (\d{3,4})", lambda m: refresh_rate(size=(int(m.group(1)), int(m.group(2))))),
    (r"keep (?:it|that|this)", lambda m: keep()),
    (r"undo(?: that| the change| it)?", lambda m: undo()),
    (rf"(?:turn )?{_SWITCH} (?:the )?(wi ?-?fi|bluetooth)|(?:turn )?(?:the )?(wi ?-?fi|bluetooth) {_SWITCH}",
     lambda m: radio("bluetooth" if "bluetooth" in (m.group(2) or m.group(3)) else "wifi", _state(m, 1, 4))),
    (r"connect to (?:the )?(?:network |wi ?-?fi )(.+)", lambda m: connect(m.group(1))),
    (r"(?:put (?:the )?(?:pc|computer) to sleep|sleep (?:the )?(?:pc|computer)|go to sleep mode)", lambda m: sleep()),
    (r"lock (?:the )?(?:pc|computer|screen)", lambda m: lock()),
    (r"(?:play|pause)(?: the)? (?:music|video|song)|play pause", lambda m: media("play")),
    (r"(next|previous) (?:song|track)", lambda m: media(m.group(1))),
    (r"(?:extend|duplicate) (?:my |the )?screens?|second screen only|pc screen only",
     lambda m: project({"extend": "extend", "duplicate": "clone", "second": "external", "pc": "internal"}[m.group(0).split()[0]])),
    (rf"(?:turn )?(?:{_SWITCH} )?(night light|do not disturb|flight mode|airplane mode)(?: {_SWITCH})?", lambda m: open_page(m.group(2))),
    (r"(?:open|show|change|manage)(?: the| my)? (speakers|microphone|startup apps|default apps|printers|clipboard)(?: settings)?",
     lambda m: open_page(m.group(1), "you asked for it")),
]


def job(t: str, original: str = ""):
    """Only called while "control" is on. None = not one of ours."""
    for pattern, run in COMMANDS:
        m = re.fullmatch(pattern, t)
        if m:
            def todo(run=run, m=m):
                try:
                    reply = run(m)
                    if getattr(reply, "reason", "") == "cannot be read":
                        return None  # this shortcut cannot do it here: the general way takes over
                    return reply
                except Exception as err:
                    return _say(res.failed, "Windows would not do that, and I cannot say it happened.", str(err)[:100], "nothing")
            return todo
    return None


def try_local(t: str, original: str = ""):
    """What "control" answers, or None."""
    todo = job(t, original)
    return todo() if todo else None



# ---------- the same for the model: a setting and a value, in any words you used ----------
PACE = {"fast": 0.0, "normal": 0.4, "slow": 1.5}


def _number(value):
    found = re.search(r"\d+", value)
    if not found:
        raise ValueError("give a number")
    return int(found.group())


def _turned_on(value):
    if value not in ("on", "off", "true", "false", "yes", "no"):
        raise ValueError("give 'on' or 'off'")
    return value in ("on", "true", "yes")


def _size(value):
    sides = re.findall(r"\d{3,4}", value)
    if len(sides) != 2:
        raise ValueError("give it like '1920 by 1080'")
    return int(sides[0]), int(sides[1])


def _pick(value, choices):
    if value not in choices:
        raise ValueError("give one of: " + ", ".join(choices))
    return value


def pace(value):
    from . import config
    config.PC_PACE = PACE[_pick(value, PACE)]
    return _say(res.ok, f"I now work at {value} speed.", "the setting was changed")


def _fans(value):
    from . import fans
    return fans.use(value)


SETTINGS = {  # name: (what changes it, what reads it or None)
    "volume": (lambda v: volume(_number(v)), lambda: windows().get_volume()),
    "mute": (lambda v: mute(_turned_on(v)), lambda: windows().get_mute()),
    "brightness": (lambda v: brightness(_number(v)), lambda: windows().get_brightness()),
    "dark mode": (lambda v: dark_mode(_turned_on(v)), lambda: windows().get_dark()),
    "power plan": (power_plan, lambda: ", ".join(windows().power_plans())),
    "refresh rate": (lambda v: refresh_rate(hz=_number(v)), lambda: windows().get_mode()),
    "resolution": (lambda v: refresh_rate(size=_size(v)), lambda: windows().get_mode()),
    "wifi": (lambda v: radio("wifi", _turned_on(v)), lambda: windows().get_radio("wifi")),
    "bluetooth": (lambda v: radio("bluetooth", _turned_on(v)), lambda: windows().get_radio("bluetooth")),
    "network": (connect, lambda: windows().current_network()),
    "screens": (lambda v: project(_pick(v, ("extend", "clone", "external", "internal"))), None),
    "fans": (_fans, None),
    "action speed": (pace, None),
}


def setting(name: str, value: str = ""):
    """Change (or, with no value, read) one setting. Any other name opens that page of Windows Settings, and says it is not done yet."""
    name, value = name.strip().lower().replace("wi-fi", "wifi"), value.strip().lower()
    app = re.fullmatch(r"volume of (.+)", name)
    write, read = (lambda v: app_volume(app.group(1), _number(v)), lambda: windows().get_app_volume(app.group(1))) if app else SETTINGS.get(name, (None, None))
    if write and not value and read:
        now = read()
        if now is None:
            return _say(res.failed, f"I cannot read the {name} on this PC.", "cannot be read", name)
        return _say(res.ok, f"The {name} is {_on(now) if isinstance(now, bool) else now}.", f"read the {name}")
    if write and (value or name == "fans"):
        try:
            reply = write(value)
        except ValueError as err:
            return res.failed(f"Nothing was changed: {err}.", "bad_arguments", say=f"I did not change the {name}.")
        if reply is not None and reply.checked != "Windows took the command":  # that one only opened the Settings page
            return reply
    elif write:
        return res.failed(f"Nothing was changed: say what the {name} should be.", "bad_arguments")
    else:
        windows().open_uri(PAGES.get(name, "ms-settings:"))
    return res.partial(f"The {name} is NOT changed yet: I only opened Windows Settings. Finish it there with pc_use (type {name!r} in 'Find a setting' if this is not "
                       "its page), then check that the switch moved.", "page_only", say=f"I opened Settings, but the {name} is not changed yet.")
