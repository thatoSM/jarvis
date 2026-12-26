"""Stopping a request that is still being worked on in the Whisper / Gemini text / Ollama paths.

The model call is a blocking network call: nothing can interrupt it from outside. So it runs in its own thread, and the
caller waits in a short loop that also watches the stop flag (Esc twice, "hey jarvis" while he thinks). On a stop the
caller stops WAITING at once. The thread is left to finish on its own, but `stopflag.supersede()` marks it cancelled:
its next PC action is refused, its stream raises Interrupted, and the brain does not save its answer."""
import threading
import time

from . import stopflag


class Stopped(Exception):
    """The request was stopped while it was being worked on."""


class GaveUp(Exception):
    """No sign of progress for too long: the request was abandoned."""


def run(fn, extra=None, poll=0.02, slow=None, give_up=None, paused=None, progress=None):
    """Call fn() in a thread and return its result. Raises Stopped as soon as the stop flag is set (or extra() is true).
    slow=(seconds, callback): called once when it has worked that long. give_up=seconds (or a function giving them): raise GaveUp.
    Time while paused() is true (your yes/no) does not count, and a change in progress() starts the clock again."""
    box = {}
    done = threading.Event()

    def work():
        stopflag.begin_task()  # this thread belongs to the instruction that is current NOW
        try:
            box["value"] = fn()
        except BaseException as err:  # re-raised in the waiting thread below
            box["error"] = err
        finally:
            done.set()

    threading.Thread(target=work, daemon=True, name="cancellable-request").start()
    worked, last, warned, mark = 0.0, time.monotonic(), False, progress() if progress else None
    while not done.wait(poll):
        now = time.monotonic()
        if not (paused and paused()):
            worked += now - last
        last = now
        if progress and (seen := progress()) != mark:
            mark, worked = seen, 0.0
        if slow and not warned and worked >= slow[0]:
            warned = True
            slow[1]()
        if give_up and worked >= (give_up() if callable(give_up) else give_up):
            stopflag.supersede_others("gave up")  # its next PC action is refused and its answer is not saved
            raise GaveUp()
        if stopflag.is_stopped() or (extra is not None and extra()):
            stopflag.supersede_others("stopped while working")
            raise Stopped()
    if "error" in box:
        raise box["error"]
    return box.get("value")
