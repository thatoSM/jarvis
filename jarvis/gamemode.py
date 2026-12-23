"""Game mode: no clicks, no typing, no pictures of the screen. On by itself while a full-screen game runs, and off again when
the game closes. "game mode on" by voice keeps it on until you say "game mode off". Only works with "fast rules" on."""
from . import features, gpumanager

_on = {"manual": False}


def set_on(value: bool):
    _on["manual"] = bool(value)


def active() -> bool:
    if not features.on("rules"):
        return False
    return _on["manual"] or gpumanager.game_running()


def why():
    """The reason PC control is refused now, or None."""
    return "game mode is on, so clicks, typing and screen pictures are off (say game mode off)" if active() else None
