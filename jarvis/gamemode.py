"""Game mode: no clicks, no typing, no pictures of the screen, and Whisper leaves the graphics card.

On by itself while a full-screen game really runs, and off by itself a few seconds after the game closes: nothing is asked
and nothing is remembered. "game mode on" (voice, tray or app) is the only way it stays on without a game.
The state is a small file, because the tray and the app are separate programs. Only works with "fast rules" on."""
import json
import sys
import threading

from . import config, features, gpumanager, winfocus

# full screen is not proof of a game for these, so they are only "a game" while Windows says so, never after you switch away
_NOT_GAMES = {"explorer.exe", "dwm.exe", "applicationframehost.exe", "searchhost.exe", "shellexperiencehost.exe", "lockapp.exe",
              "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "python.exe", "pythonw.exe", "vlc.exe"}


def _file():
    return config.DATA_DIR / "gamemode.json"


def _state() -> dict:
    try:
        value = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _save(manual, game=None):
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _file().write_text(json.dumps({"manual": bool(manual), **({"game": game} if game else {})}), encoding="utf-8")


def set_on(value: bool):
    _save(value, _state().get("game"))


def game_running() -> bool:
    """A game is full screen now, or the one that was still has its window (you switched away with alt+tab)."""
    state = _state()
    known = state.get("game")
    if gpumanager.game_running():
        front = winfocus.front_program()
        if front and front[1] not in _NOT_GAMES and list(front) != known:
            _save(state.get("manual"), list(front))
        return True
    if not known:
        return False
    if winfocus.has_window(*known):
        return True
    _save(state.get("manual"))  # the game has closed
    return False


def clear_leftover():
    """At start: forget a game that is no longer running (and the old "held" switch, which stayed on after the game)."""
    state = _state()
    if state:
        known = state.get("game")
        _save(state.get("manual"), known if known and winfocus.has_window(*known) else None)


def active() -> bool:
    if not features.on("rules"):
        return False
    return game_running() or bool(_state().get("manual"))  # the game first: it has to be noticed even when switched on by hand


def why():
    """The reason PC control is refused now, or None."""
    if not active():
        return None
    if _state().get("manual"):
        return "game mode is on, so clicks, typing and screen pictures are off (say game mode off)"
    return "a game is running, so clicks, typing and screen pictures are off until you close it"


def tick(was_on: bool, transcriber=None) -> bool:
    """Called by the rules loop. Frees or takes back the graphics card."""
    on = active()
    if transcriber is None:
        stt = sys.modules.get("jarvis.stt")  # only if Whisper is loaded in this program
        transcriber = getattr(stt.Transcriber, "current", None) if stt else None
    if transcriber is not None and on != was_on:
        if on:
            transcriber.free_gpu()
        else:  # loading takes seconds: not on the rules thread
            threading.Thread(target=transcriber.take_gpu, daemon=True, name="whisper-gpu").start()
    return on
