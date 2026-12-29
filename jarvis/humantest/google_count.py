"""Counts every request the real-use run sends to Google, per model, and how each one ended.

WHY (29 December): the free limit ran out twice. Before a full run, the last one's counts say whether it fits in what is left.
Two different errors: 429 or "exceeded your current quota" is our limit; 503 or 504 is Google overloaded."""
import collections
import functools
import re

LIMIT = re.compile(r"\b429\b|RESOURCE_EXHAUSTED|exceeded your current quota", re.I)
OVERLOADED = re.compile(r"\b50[34]\b|\bUNAVAILABLE\b|DEADLINE_EXCEEDED|overloaded|experiencing high demand", re.I)
counts = collections.Counter()  # (model, "sent" | "our limit" | "overloaded" | "other error")


def kind(text: str) -> str:
    return "our limit" if LIMIT.search(text or "") else "overloaded" if OVERLOADED.search(text or "") else ""


def note(model, error: str = None) -> None:
    model = str(model or "?").removeprefix("models/")
    if error is None:
        counts[model, "sent"] += 1
    else:
        counts[model, kind(error) or "other error"] += 1
        for quota in set(re.findall(r"quotaId\W+([\w-]+)", error)):  # names the limit: per minute or per day
            counts[model, f"limit hit: {quota}"] += 1


def _counted(owner, name):
    original = getattr(owner, name)

    @functools.wraps(original)
    def call(self, *args, **kwargs):
        model = kwargs.get("model") or (args[0] if args else "?")
        note(model)
        try:
            return original(self, *args, **kwargs)
        except Exception as err:
            note(model, str(err))
            raise
    setattr(owner, name, call)


def install() -> None:
    """Wrap google-genai's own calls, so every part of Jarvis is counted without knowing about it. Test runs only."""
    from google.genai import live, models
    _counted(models.Models, "generate_content")
    _counted(models.Models, "generate_content_stream")
    _counted(models.AsyncModels, "generate_content")
    _counted(live.AsyncLive, "connect")  # one Live conversation; the turns in it are counted from the log


def summary(log: str = "") -> dict:
    found = {}
    for (model, what), n in sorted(counts.items()):
        found.setdefault(model, {})[what] = n
    found["live turns"] = len(re.findall(r"^\[live\] turn:", log or "", re.M))
    return found


def add(summaries) -> dict:
    """The totals of several jobs' summaries."""
    total = {}
    for one in summaries:
        for model, value in one.items():
            if isinstance(value, dict):
                for what, n in value.items():
                    total.setdefault(model, {})[what] = total.get(model, {}).get(what, 0) + n
            else:
                total[model] = total.get(model, 0) + value
    return total
