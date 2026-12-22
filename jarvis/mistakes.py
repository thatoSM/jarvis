""""That was wrong" and "fix that".

The mistake log is OFF unless MISTAKE_LOG=1. "Fix that, it should be X" is your explicit request, so it saves one test case
(what was heard, what you wanted). Both files stay in data/ on this PC; "delete my logs" removes them."""
import json
import time

from . import config, failures, hearme, trace

last = None  # (heard, answered) of the newest exchange, in memory only


def note(heard, answered):
    global last
    last = (heard, answered)


def _append(path, row):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def cases():
    try:
        return [json.loads(line) for line in config.TEST_CASES_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]
    except (OSError, ValueError):
        return []


def wrong():
    if config.RECORD_FAILURES:
        failures.save(*(last or ("", "")))
        if config.MISTAKE_LOG and last:
            _append(config.MISTAKE_LOG_FILE, {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "heard": last[0], "answered": last[1]})
        return "Saved the last 30 seconds on this PC."
    if not last:
        return "There is nothing to mark yet."
    if not config.MISTAKE_LOG:
        return "The mistake log is off. Put MISTAKE_LOG=1 in your .env file to keep mistakes, or say fix that and tell me what you meant."
    _append(config.MISTAKE_LOG_FILE, {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "heard": last[0], "answered": last[1]})
    return "Noted as a mistake."


def fix(meant=""):
    if not last:
        return "There is nothing to fix yet."
    if not meant:
        return "Say: fix that, it should be, and then what you meant."
    _append(config.TEST_CASES_FILE, {"heard": last[0], "answered": last[1], "meant": meant})
    return f"Saved as a test case: when you say it that way, you mean {meant}."


def delete_all():
    gone = failures.delete_all() + hearme.delete_all()
    for path in (config.MISTAKE_LOG_FILE, config.TEST_CASES_FILE, config.ACTION_LOG_FILE, *trace.files()):
        if path.exists():
            path.unlink()
            gone += 1
    return f"Deleted {gone} log files."
