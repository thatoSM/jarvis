"""Stopping a request that is still being worked on in the Whisper / Gemini text / Ollama paths.

The model call is a blocking network call: nothing can interrupt it from outside. So it runs in its own thread, and the
caller waits in a short loop that also watches the stop flag (Esc twice, "hey jarvis" while he thinks). On a stop the
caller stops WAITING at once. The thread is left to finish on its own, but `stopflag.supersede()` marks it cancelled:
its next PC action is refused, its stream raises Interrupted, and the brain does not save its answer."""
import threading

from . import stopflag


class Stopped(Exception):
    """The request was stopped while it was being worked on."""


def run(fn, extra=None, poll=0.02):
    """Call fn() in a thread and return its result. Raises Stopped as soon as the stop flag is set (or extra() is true)."""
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
    while not done.wait(poll):
        if stopflag.is_stopped() or (extra is not None and extra()):
            stopflag.supersede_others("stopped while working")
            raise Stopped()
    if "error" in box:
        raise box["error"]
    return box.get("value")
