"""Full-screen games. There is no game mode: looking at the screen is never blocked.

One fixed rule: no click and no key is ever sent into a full-screen game that is in front. And while one runs, Whisper
leaves the graphics card, so the game gets all of it."""
import sys
import threading

from . import gpumanager, winfocus

# full screen is not proof of a game for these, so they are never remembered as one after you switch away
_NOT_GAMES = {"explorer.exe", "dwm.exe", "applicationframehost.exe", "searchhost.exe", "shellexperiencehost.exe", "lockapp.exe",
              "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "python.exe", "pythonw.exe", "vlc.exe"}
REFUSAL = "a full-screen game is in front, and I never send clicks or keys into a game"
_game = None  # the game last seen full screen: (window, program)


def in_front() -> bool:
    return gpumanager.game_running()


def running() -> bool:
    """A game is full screen now, or the one that was still has its window (you switched away with alt+tab)."""
    global _game
    if gpumanager.game_running():
        front = winfocus.front_program()
        if front and front[1] not in _NOT_GAMES:
            _game = tuple(front)
        return True
    if _game and winfocus.has_window(*_game):
        return True
    _game = None
    return False


def input_refusal():
    """Why no click or key may be sent now, or None. Checked right before every input."""
    return REFUSAL if in_front() else None


def tick(was_on: bool, transcriber=None) -> bool:
    """Called by the rules loop. Frees or takes back the graphics card."""
    on = running()
    if transcriber is None:
        stt = sys.modules.get("jarvis.stt")  # only if Whisper is loaded in this program
        transcriber = getattr(stt.Transcriber, "current", None) if stt else None
    if transcriber is not None and on != was_on:
        if on:
            transcriber.free_gpu()
        else:  # loading takes seconds: not on the rules thread
            threading.Thread(target=transcriber.take_gpu, daemon=True, name="whisper-gpu").start()
    return on
