"""Did the last PC step really work? Keeps the evidence for one request, so the final answer cannot claim more than was seen.

pc.py records one result per checked step (record). When the request ends, correction() says what must be added to an answer
that sounds like success while the latest check failed."""
import re
import threading

_lock = threading.Lock()
_state = {"ok": None, "what": "", "fails": 0}
# Words that already admit a problem: an answer containing one needs no extra warning.
_ADMITS = re.compile(r"\b(could ?n[o']t|can ?n[o']t|can't|did ?n[o']t|didn't|unable|not able|failed|fail|wasn't|isn't|not sure|"
                     r"unverified|not verified|may not|might not|don't know|do not know|sorry)\b", re.I)


def reset() -> None:
    """A new user request: nothing carries over."""
    with _lock:
        _state.update(ok=None, what="", fails=0)


def record(ok: bool, what: str = "") -> int:
    """Remember the newest check. Returns how many checks have failed in a row in this request (0 after a success)."""
    with _lock:
        _state["ok"] = ok
        _state["what"] = "" if ok else what
        _state["fails"] = 0 if ok else _state["fails"] + 1
        return _state["fails"]


def fails() -> int:
    return _state["fails"]


def correction(answer: str) -> str:
    """Text to add to the answer, or '' when the answer is fine. Only the NEWEST check counts: a later success clears a failure."""
    with _lock:
        if _state["ok"] is not False:
            return ""
        what = _state["what"]
    if _ADMITS.search(answer or ""):
        return ""
    return f"But I could not confirm that on the screen ({what}), so it may not have worked."
