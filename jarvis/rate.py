"""Google's free limit per minute, counted here, so that a full model is passed over at once and not waited for."""
import collections
import threading
import time

# requests a minute on the free tier (AI Studio, 2 January 2027). A model that is not listed is not counted: its 429 says it.
PER_MINUTE = {"gemini-3.5-flash-lite": 15, "gemini-3.5-flash": 5, "gemini-3.8-flash": 5}
_sent = collections.defaultdict(collections.deque)
_lock = threading.Lock()


def sent(model: str) -> None:
    with _lock:
        _sent[model].append(time.monotonic())


def full(model: str) -> bool:
    limit = PER_MINUTE.get(model)
    if not limit:
        return False
    with _lock:
        times = _sent[model]
        while times and time.monotonic() - times[0] >= 60:
            times.popleft()
        return len(times) >= limit


def free(models) -> list:
    """The models with room left this minute; all of them when none has, since a try is better than no answer."""
    return [m for m in models if not full(m)] or list(models)


def generate(client, model: str, **kwargs):
    """The one way a picture or a text step is asked of Google, so that every one of them is counted."""
    sent(model)
    return client.models.generate_content(model=model, **kwargs)


def reset() -> None:
    with _lock:
        _sent.clear()
