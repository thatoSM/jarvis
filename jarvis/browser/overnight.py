"""While you sleep: the day's failed browser jobs are tried again in the hidden read-only window, and what works is saved as a
script. Only jobs that read. Nothing is sent, bought, deleted or signed in to. In the morning, one line."""
import datetime
import json

from .. import config, request
from . import agent, engine, guard, scripts

MOST = 5


def path():
    return config.DATA_DIR / "overnight.json"


def state() -> dict:
    try:
        return json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(value: dict) -> None:
    path().parent.mkdir(parents=True, exist_ok=True)
    path().write_text(json.dumps(value), encoding="utf-8")


def failed_tasks(entries, now: datetime.datetime) -> list:
    """Read-only jobs of the last day that failed and never worked since."""
    since = (now - datetime.timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    last = {}
    for entry in entries:
        if entry.get("time", "") >= since and entry.get("how") in ("model", "rehearsed", "script", "overnight"):
            last[entry.get("task", "")] = entry.get("ok")
    return [task for task, ok in last.items() if not ok and guard.read_only_task(task)][:MOST]


def run(now: datetime.datetime = None) -> str:
    now = now or datetime.datetime.now()
    tasks, fixed = failed_tasks(agent.history(), now), 0
    _save({"date": now.strftime("%Y-%m-%d"), "line": "", "told": True})  # marked first: a crash must not repeat it all night
    for task in tasks:
        with engine.hidden("overnight"), request.Request(task).tool():
            ok, sentence, model, steps = agent.work(task)
        saved = ok and scripts.save(task, steps)
        fixed += bool(saved)
        agent.log(task, model, bool(saved), how="overnight", said=sentence)
    if not tasks:
        line = ""
    else:
        line = f"Overnight I retried {len(tasks)} failed browser {'job' if len(tasks) == 1 else 'jobs'} and fixed {fixed}."
    _save({"date": now.strftime("%Y-%m-%d"), "line": line, "told": not line})
    return line


def due(now: datetime.datetime) -> bool:
    """Once a day between 01:00 and noon (noon: so a PC that was off all night still does it in the morning)."""
    return 1 <= now.hour < 12 and state().get("date") != now.strftime("%Y-%m-%d")


def morning_report(now: datetime.datetime) -> str:
    """The line to show now, once, or ""."""
    value = state()
    if value.get("told", True) or now.hour < 6:
        return ""
    _save({**value, "told": True})
    return value.get("line", "")
