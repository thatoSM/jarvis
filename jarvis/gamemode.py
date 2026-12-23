"""Game mode: no clicks, no typing, no pictures of the screen. On by voice, or by itself while a full-screen game runs, and it
stays on until you say "game mode off" (that is how it asks before PC control comes back). Only works with "fast rules" on."""
from . import features, gpumanager

_on = {"manual": False}


def set_on(value: bool):
    _on["manual"] = bool(value)


def active() -> bool:
    if not features.on("rules"):
        return False
    if gpumanager.game_running():
        _on["manual"] = True  # stays on after the game, until you say so
    return _on["manual"]


def why():
    """The reason PC control is refused now, or None."""
    return "game mode is on, so clicks, typing and screen pictures are off (say game mode off)" if active() else None
