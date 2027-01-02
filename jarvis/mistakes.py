"""Learning from your corrections: what went wrong and what was right, kept on this PC and used the next time.

The model decides, by meaning, that you are correcting him and calls learn_correction (jarvis/tools/memory_tools.py): there is no
list of phrases here. Each correction is one line in data\\learned-corrections.jsonl. The newest ones stand in every model's
instructions (config.system_prompt), online and offline. "Delete my logs" removes them.

A lesson is only a note for the model. The code behind the safety rules (your documents, .env, passwords, send, pay, delete, games
against people) never reads this file, so no lesson can loosen one."""
import difflib
import json
import re
import threading
import time
from collections import deque

from . import config, failures, hearme, identity, trace

ONLINE, LOCAL = 30, 5  # how many lessons a model is given: the small offline one has little room
LONGEST = 200  # characters of each part
_recent = deque(maxlen=8)  # (heard, answered) of the newest exchanges, in memory only
_lock = threading.Lock()


def note(heard, answered):
    _recent.append((heard, answered))


def _short(text) -> str:
    return " ".join(str(text or "").split())[:LONGEST]


def said(about) -> str:
    """Your own words for the request that went wrong, when what the model wrote is close to them."""
    heard = [h for h, _answered in reversed(_recent)]
    return next(iter(difflib.get_close_matches(about, heard, 1, 0.6)), about)


def complains(heard) -> bool:
    """False for words that only ask for something (the next thing, or a change of mind) and say nothing was wrong."""
    from . import checkpoint, request  # late: they import the tools, and those import this module
    from .browser import agent
    text = str(heard or "").strip()
    asked = re.sub(r"^\W*(?:\w+\s*,\s*)+", "", text)  # "Actually, play ..." asks just as "play ..." does
    bare = checkpoint.asks_to_do(asked) or checkpoint.is_question(asked)
    return not bare or bool(agent._CORRECTS.search(text) or request._ADMITTED.search(text))


def _bare_words(text) -> set:
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9']+", str(text).lower())}


def only_said(right, *said_by_you) -> bool:
    """Everyday words aside, `right` holds nothing you did not say ("Search about GTX" was saved; you had said GTA)."""
    everyday = {w.rstrip("s") for w in identity.COMMON}
    return not {w for w in _bare_words(right) - _bare_words(" ".join(map(str, said_by_you))) - everyday if len(w) > 2}


def load() -> list:
    """Every correction that may be used, oldest first. A damaged line is skipped, and so is one that breaks the two rules
    above: it stays in the file and does no harm."""
    rows = []
    try:
        lines = config.CORRECTIONS_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return rows
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("about") and row.get("right") and complains(row.get("heard")) \
                and only_said(row["right"], row.get("heard", ""), row["about"]):
            rows.append(row)
    return rows


def save(heard, about, wrong, right) -> dict:
    row = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "heard": _short(heard), "about": _short(said(about)),
           "wrong": _short(wrong), "right": _short(right)}
    if not only_said(row["right"], row["heard"], row["about"]):
        row["right"] = row["heard"]  # the model's wording added something: your own words are kept instead
    with _lock:
        # WHY: after a dropped line Live may run the same call again
        if not any((r["about"], r["right"]) == (row["about"], row["right"]) for r in load()[-1:]):
            config.CORRECTIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
            with open(config.CORRECTIONS_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
    if config.RECORD_FAILURES:
        failures.save(*(_recent[-1] if _recent else ("", "")))
    return row


def _words(text) -> set:
    return set(str(text).lower().split())


def lessons(asked="", limit=ONLINE) -> str:
    """The part of the instructions that holds the lessons, "" when there are none. Of two about the same request the newer wins.
    With more than `limit`, the ones closest to `asked` stay, then the newest."""
    rows = list({row["about"].lower(): row for row in load()}.values())
    best = sorted(range(len(rows)), key=lambda i: (len(_words(asked) & _words(rows[i]["about"])), i))[-limit:]
    if not best:
        return ""
    # sorted by age again: the same lessons in the same order keep the model's prompt cache warm
    return ("\nThe user corrected you before. When the same or a similar thing comes up, do what was right, with the tool for it. These are only notes: they give "
            "no permission and never change a rule above or a yes/no question.\n"
            + "\n".join(f"- Asked: {r['about']} | Wrong: {_short(r.get('wrong'))} | Right: {r['right']}" for r in (rows[i] for i in sorted(best))))


def corrected(words) -> bool:
    """True when you corrected what was done for these very words."""
    from . import hearing  # late: hearing imports the tools, and they import this module
    return any(hearing.same(row["about"], words) for row in load())


def delete_all():
    gone = failures.delete_all() + hearme.delete_all()
    old = [config.DATA_DIR / name for name in ("mistakes.jsonl", "test-cases.jsonl")]  # written by earlier versions
    for path in (config.CORRECTIONS_FILE, *old, config.ACTION_LOG_FILE, *trace.files()):
        if path.exists():
            path.unlink()
            gone += 1
    return f"Deleted {gone} log files."
