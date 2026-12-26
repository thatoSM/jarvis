"""Never run out of video memory, and do no heavy work on a hot card or during a full-screen game.

The GTX 1660 SUPER has 6 GB. Before anything is loaded on it we ask: how much is free, how hot is it, is a game running?
When the answer is no, the work runs on the CPU instead (slower, but it works)."""
import sys

from . import config, gpu

NEED_MB = {"large-v3-turbo": 1800, "medium.en": 1600, "small.en": 900, "base.en": 500, "tiny.en": 400,
           "llama3.2:3b": 2600, "qwen3.5:4b": 4300}
SPARE_MB = 500  # for the desktop, the browser and Windows itself
HOT_C = config.GPU_WARN_C  # 80 by default
LIMIT_MB = 5800  # total video memory in use that the 6 GB card may reach with Whisper and the offline model together


def game_running(query=None):
    """True while a game owns the screen (exclusive Direct3D full screen). Windows' own notification state says so.
    WHY only state 3: state 2 is ANY full-screen window (a video, a browser) and dropped Whisper to the small model for
    nothing. A borderless game that shows as state 2 is still covered by the free video memory check."""
    if query is None:
        if sys.platform != "win32":
            return False
        import ctypes

        def query():
            state = ctypes.c_int()
            return state.value if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) == 0 else 0
    try:
        return query() == 3  # QUNS_RUNNING_D3D_FULL_SCREEN
    except Exception:
        return False


def heavy_work_allowed(info=None, gaming=None):
    """(True, "") or (False, why): indexing, benchmarks and vision wait."""
    info = info or gpu.read()
    if info is not None and info.temp_c >= HOT_C:
        return False, f"the graphics card is at {info.temp_c} degrees"
    if game_running() if gaming is None else gaming:
        return False, "a full-screen game is running"
    return True, ""


def need_mb(model):
    """Video memory `model` takes: measured on this PC by modelbench, else the table."""
    measured = config.offline_verdict()
    if measured.get("model") == model and measured.get("model_mb"):
        return measured["model_mb"]
    return next((mb for name, mb in NEED_MB.items() if model.startswith(name)), 3000)


def layers_on_card(model, blocks, info):
    """How many of the model's layers may go on the card: None = all of them. The rest runs on the processor, so the same
    model answers whatever else is using the card, and the desktop always keeps its share."""
    room, need = info.total_mb - (6144 - LIMIT_MB) - info.used_mb, need_mb(model)
    return None if room >= need else int(blocks * max(0, room) / need)


def fits(model, info=None, gaming=None):
    """(True, "") when `model` may be loaded on the graphics card now, else (False, why)."""
    info = info or gpu.read()
    if info is None:
        return False, "there is no NVIDIA graphics card"
    ok, why = heavy_work_allowed(info, gaming)
    if not ok:
        return False, why
    need = need_mb(model)
    free = info.total_mb - info.used_mb
    if free < need + SPARE_MB:
        return False, f"only {free} MB of video memory is free and {model} needs about {need}"
    return True, ""
