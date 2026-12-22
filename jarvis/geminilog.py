"""One line per Gemini failure in data/gemini-failures.csv (time, where, why). Never raises: a log must not break a reply."""
import csv
import threading
import time

from . import config, look

_lock = threading.Lock()


def record(where: str, why: str) -> None:
    look.now.problem(sentence(why))  # the bar turns red for a few seconds
    try:
        path = config.GEMINI_FAIL_LOG
        path.parent.mkdir(parents=True, exist_ok=True)
        with _lock:
            new = not path.exists()
            with open(path, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["time", "where", "why"])
                w.writerow([time.strftime("%Y-%m-%d %H:%M:%S"), where, why[:300]])
    except OSError:
        pass


def explain(err) -> str:
    """A short reason, fit to say aloud after "because": the likely cause, not the raw error text."""
    code = getattr(err, "code", None) or getattr(err, "status_code", None)
    text = f"{type(err).__name__} {err}".lower()
    if code == 429 or any(w in text for w in ("429", "resource_exhausted", "quota")):
        return "the free quota is used up for now"
    if code in (500, 502, 503, 504) or any(w in text for w in ("503", "unavailable", "overloaded")):
        return "Google's servers are overloaded"
    if code in (401, 403) or any(w in text for w in ("api key", "api_key", "permission_denied", "unauthenticated", "403", "401")):
        return "the API key was refused (put a new free one in the .env file)"
    if code == 404 or "not found" in text:
        return "the model name was not found"
    if any(w in text for w in ("timeout", "timed out", "getaddrinfo", "connect", "network", "name resolution", "unreachable", "offline")):
        return "there is no internet connection"
    if "key missing" in text:
        return "there is no API key in .env"
    return f"of an error ({type(err).__name__})"


def sentence(err, next_step: str = "") -> str:
    """ONE spoken sentence: what failed and why, then what happens now."""
    return f"Gemini isn't working because {explain(err)}" + (f", so {next_step}." if next_step else ".")
