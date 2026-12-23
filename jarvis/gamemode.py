"""Game mode: no clicks, no typing, no pictures of the screen, and Whisper leaves the graphics card. On by itself while a
full-screen game runs. When the game closes it stays on until you say yes, by "game mode off", the tray or the app.
The switch is a small file, because the tray and the app are separate programs. Only works with "fast rules" on."""
import json
import sys
import threading

from . import config, features, gpumanager


def _file():
    return config.DATA_DIR / "gamemode.json"


def _state() -> dict:
    try:
        return json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(**value):
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _file().write_text(json.dumps(value), encoding="utf-8")


def set_on(value: bool):
    _save(manual=bool(value))  # "off" also answers the question after a game


def active() -> bool:
    if not features.on("rules"):
        return False
    state = _state()
    if gpumanager.game_running():
        if not state.get("held"):
            _save(manual=state.get("manual", False), held=True)
        return True
    return bool(state.get("manual") or state.get("held"))


def why():
    """The reason PC control is refused now, or None."""
    if not active():
        return None
    if _state().get("held") and not _state().get("manual") and not gpumanager.game_running():
        return "the game has closed but game mode is still on (say game mode off and PC control comes back)"
    return "game mode is on, so clicks, typing and screen pictures are off (say game mode off)"


def tick(was_on: bool, alert, transcriber=None) -> bool:
    """Called by the rules loop. Frees or takes back the graphics card, and asks once after a game closes."""
    on = active()
    if transcriber is None:
        stt = sys.modules.get("jarvis.stt")  # only if Whisper is loaded in this program
        transcriber = getattr(stt.Transcriber, "current", None) if stt else None
    if transcriber is not None and on != was_on:
        if on:
            transcriber.free_gpu()
        else:  # loading takes seconds: not on the rules thread
            threading.Thread(target=transcriber.take_gpu, daemon=True, name="whisper-gpu").start()
    state = _state()
    if state.get("held") and not state.get("manual") and not state.get("asked") and not gpumanager.game_running():
        _save(held=True, asked=True)
        alert("The game has closed. Say game mode off to give PC control back.")
    return on
