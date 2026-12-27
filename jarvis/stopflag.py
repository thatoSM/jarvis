"""One "stop" switch for everything Jarvis does on its own: PC actions, queued tool calls, spoken audio.

Who flips it: "hey jarvis" while he is busy, Esc pressed twice, or you saying "stop" (jarvis/interrupt.py, jarvis/live.py).
Who looks at it: every PC action, before it runs (jarvis/tools/pc.py), and every @destructive tool (jarvis/confirm.py).
A tool that is already running cannot be killed halfway, but the NEXT action refuses, so a stopped task ends within one action.

Moving the mouse does not stop the task, it pauses it: the next action waits until the mouse has been still for
MOUSE_PAUSE_SECONDS (or gives up and says so after PAUSE_GIVE_UP seconds).

The flag is cleared when you give a new instruction (live.py does that), never by time alone."""
import contextlib
import threading
import time

from . import config, look, overlay, result

_lock = threading.Lock()
_stopped = False
_reason = ""
_stopped_at = 0.0
_pause_until = 0.0
_generation = 0  # bumped when a newer instruction replaces the running one ("do this instead"): older tool threads give up
_ctx = threading.local()  # the generation a tool thread started in
_acting = 0  # how many of OUR actions are running right now (the mouse moves because of us, not because of you)
_acted_until = 0.0  # our own mouse movement can arrive a moment late: ignore it until then
history = []  # (time, reason) of every stop, for the log and the tests

STOP_PHRASES = ("stop", "cancel", "abort", "halt", "never mind", "nevermind", "enough", "that's enough", "hold on", "wait stop")


def is_stop_phrase(text: str) -> bool:
    """True when a transcript is just a stop command ("stop", "hey jarvis stop", "no stop it"). A long sentence that
    merely contains the word is not one."""
    import re
    words = re.findall(r"[a-z']+", text.lower())
    words = [w for w in words if w not in ("hey", "jarvis", "please", "now", "it", "right", "okay", "ok", "just", "no", "yes")]
    if not words or len(words) > 3:
        return False
    return " ".join(words) in STOP_PHRASES or words[0] in ("stop", "cancel", "abort", "halt")


def request_stop(reason: str, now=None) -> None:
    global _stopped, _reason, _stopped_at
    with _lock:
        _stopped, _reason = True, reason
        _stopped_at = time.monotonic() if now is None else now
        history.append((_stopped_at, reason))
        del history[:-50]
    look.now.counts["stops"] += 1  # the app's reactor freezes and turns to listening
    overlay.clear()  # a ring still on screen would say "next click is here" after you told him to stop


def begin_task() -> None:
    """Called at the start of a tool thread: remember which instruction this task belongs to."""
    _ctx.gen = _generation


def supersede(reason: str = "newer instruction") -> None:
    """Cancel every task that started before now (Gemini says the old tool call was cancelled by what you said next)."""
    global _generation
    with _lock:
        _generation += 1
        history.append((time.monotonic(), reason))


def supersede_others(reason: str = "newer instruction") -> None:
    """Like supersede(), but the calling thread keeps going: it is the one that is doing the cancelling (the waiting loop
    in cancel.run), so it must not be marked cancelled itself."""
    supersede(reason)
    if hasattr(_ctx, "gen"):
        begin_task()


def is_new_instruction(text: str) -> bool:
    """True when `text` (what you said since the stop) is a real instruction: not empty, not just "hey jarvis", not "stop"."""
    import re
    words = [w for w in re.findall(r"[a-z']+", text.lower()) if w not in ("hey", "jarvis", "please", "now", "okay", "ok")]
    return bool(words) and not is_stop_phrase(text)


def clear(reason: str = "") -> None:
    global _stopped, _reason, _pause_until
    with _lock:
        _stopped, _reason, _pause_until = False, "", 0.0


def cancelled() -> bool:
    """True when the task running in THIS thread was stopped or replaced. Streams and brains look at it between chunks,
    and before saving an answer nobody wanted (the non-Live paths: Whisper + Gemini text or Ollama)."""
    return _stopped or getattr(_ctx, "gen", _generation) != _generation


_busy = 0  # how many requests are being worked on in the non-Live paths (thinking or speaking)


@contextlib.contextmanager
def busy():
    """Wrap one request in the Whisper/Gemini/Ollama paths. A stop (Esc twice, "hey jarvis") only counts while busy:
    a stray Esc at an idle desk must not cancel your NEXT request."""
    global _busy
    with _lock:
        _busy += 1
    clear()  # a fresh request starts with no stop pending
    try:
        yield
    finally:
        with _lock:
            _busy -= 1


def is_busy() -> bool:
    return _busy > 0


def request_stop_if_busy(reason: str, now=None) -> bool:
    if not is_busy():
        return False
    request_stop(reason, now)
    return True


def is_stopped() -> bool:
    return _stopped


def stopped_at() -> float:
    return _stopped_at


def reason() -> str:
    return _reason


def pause_for(seconds: float, now=None) -> None:
    """Hold the next action for `seconds` (the mouse moved)."""
    global _pause_until
    with _lock:
        _pause_until = max(_pause_until, (time.monotonic() if now is None else now) + seconds)


def is_paused(now=None) -> bool:
    return (time.monotonic() if now is None else now) < _pause_until


@contextlib.contextmanager
def acting():
    """Wrap one of our own actions: mouse movement while it runs (and a moment after) is ours, not yours."""
    global _acting, _acted_until
    with _lock:
        _acting += 1
    try:
        yield
    finally:
        with _lock:
            _acting -= 1
            _acted_until = time.monotonic() + 0.4


def is_acting(now=None) -> bool:
    return _acting > 0 or (time.monotonic() if now is None else now) < _acted_until


def refusal(sleep=time.sleep, now=time.monotonic) -> str | None:
    """Call before an action. None = go ahead. Otherwise the text to return to the model instead of acting.
    A mouse pause is waited out here (in the tool's own thread), so nothing else is blocked."""
    if _stopped:
        return result.refused(f"STOPPED by the user ({_reason}). Do nothing more on the PC. Say you stopped and wait for the next instruction.", "stopped", "I stopped.")
    if getattr(_ctx, "gen", _generation) != _generation:
        return result.refused("CANCELLED: the user gave a newer instruction. Do nothing more for the old task.", "cancelled", "I dropped that for your newer request.")
    give_up = now() + config.PAUSE_GIVE_UP
    while is_paused(now()):
        if _stopped:
            break
        if now() > give_up:
            return result.refused("PAUSED: the user is using the mouse and did not stop. I did not act. Ask them to say when to carry on.", "paused",
                                  "You were using the mouse, so I did not act. Say when to carry on.")
        sleep(0.05)
    if _stopped:
        return result.refused(f"STOPPED by the user ({_reason}). Do nothing more on the PC. Say you stopped and wait for the next instruction.", "stopped", "I stopped.")
    return None
