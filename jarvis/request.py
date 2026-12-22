"""One Request = one thing you asked for. It owns your words, the yes/no permission, every tool call made for it, the results,
and what was said back. Nothing about one request lives anywhere else, so an old request can never borrow a new one's
permission, and one request is answered once."""
import contextlib
import difflib
import json
import re
import threading
import time

from . import config

_local = threading.local()

# Arguments that can hold what you typed, wrote or asked to be remembered: only their length is logged.
PRIVATE_ARGS = ("text", "content", "note", "fact", "value", "steps", "instruction", "query", "question", "body", "password")
# Tools whose result is what is on your screen or in your memory: only "ok" or the failure is logged.
PRIVATE_RESULTS = ("pc_look", "pc_read_screen", "pc_wait_for", "recall_facts", "list_notes", "search_notes", "search_studystash", "web_search")
_FAILED = re.compile(r"^\W*(?:nothing|pc control failed|not run|not opened|i won't|i could not|i did not|i cannot|could ?n.t|cannot|"
                     r"stopped|cancelled|paused|the user said no|i did not get a yes|wrong arguments|there is no|that is|the tab in front|"
                     r"i can only|the screen|closed 0)|\bfailed\b|did not finish|not verified", re.I)


def failed(result) -> bool:
    return bool(_FAILED.search(str(result).split("\n", 1)[0])) or "Check: NOT VERIFIED" in str(result)


def reason_of(result) -> str:
    """The failure in one line, without the quoted names, so the same problem with another name counts as the same reason."""
    line = str(result).split("\n", 1)[0]
    return re.sub(r"'[^']*'|\"[^\"]*\"|\d+", "_", line)[:80]


def safe_args(args: dict) -> dict:
    return {k: (f"<{len(str(v))} characters>" if k.lower() in PRIVATE_ARGS else str(v)[:120]) for k, v in (args or {}).items()}


def safe_result(name, args, result) -> str:
    line = str(result).split("\n", 1)[0]
    if name in PRIVATE_RESULTS:
        return line[:120] if failed(line) else "ok"
    if name.startswith("pc_"):
        line = re.sub(r"'[^']{0,200}'|\"[^\"]{0,200}\"", "'...'", line)  # element names and typed words
    for k, v in (args or {}).items():
        if k.lower() in PRIVATE_ARGS and len(str(v)) > 2:
            line = line.replace(str(v), "...")
    return line[:160]


class Request:
    def __init__(self, words: str = ""):
        self.words = (words or "").strip()
        self.turn_open = False  # the non-Live paths: open while one spoken request is being answered
        self.running = 0  # tool calls still running: the permission stays open until they end
        self.stopped = False
        self.asked = False  # a yes/no question was asked for this request
        self.declined = set()  # questions already answered with no
        self.calls = []  # (name, safe arguments, safe result, failed)
        self.fails = {}  # (tool, reason) -> how often
        self.spoken = []  # what has been said back for this request
        self._lock = threading.Lock()

    # --- permission ---
    def open(self) -> bool:
        return not self.stopped and (self.turn_open or self.running > 0)

    def stop(self) -> None:
        self.stopped = True

    @contextlib.contextmanager
    def tool(self):
        """Run one tool call in this thread on behalf of this request."""
        before = getattr(_local, "request", None)
        _local.request = self
        with self._lock:
            self.running += 1
        try:
            yield self
        finally:
            with self._lock:
                self.running -= 1
            _local.request = before

    # --- tool calls ---
    def gave_up(self, name):
        """Text to return instead of running `name` again, once it has failed twice for the same reason."""
        for (tool, reason), count in self.fails.items():
            if tool == name and count >= 2:
                return (f"NOT RUN: {name} already failed twice for the same reason ({reason}). Do not call it again for this request. "
                        "Use a different way, or tell the user once what did not work.")
        return None

    def record(self, name, args, result) -> None:
        bad = failed(result)
        entry = (name, safe_args(args), safe_result(name, args, result), bad)
        self.calls.append(entry)
        if bad:
            key = (name, reason_of(result))
            self.fails[key] = self.fails.get(key, 0) + 1
        log_call(*entry)

    def outcome(self) -> str:
        """One plain sentence about the last tool, for when nothing else said how it went."""
        if not self.calls:
            return ""
        name, _args, result, bad = self.calls[-1]
        first = re.split(r"(?<=[.!?])\s", result.strip())[0]
        if result == "ok":
            return "Done."
        return first if len(first) < 140 else ("That did not work." if bad else "Done.")

    # --- what is said back ---
    def already_said(self, text: str) -> bool:
        new = _plain(text)
        return bool(new) and any(difflib.SequenceMatcher(None, new, _plain(old)).ratio() >= 0.75 or new in _plain(old) for old in self.spoken)


def _plain(text) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (text or "").lower()))


def bound():
    """The request whose tool is running in this thread, else None."""
    return getattr(_local, "request", None)


def log_call(name, args, result, bad) -> None:
    """One line per tool call in data/tool-calls.jsonl. Never typed text or secrets (see safe_args / safe_result)."""
    line = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "tool": name, "args": args, "result": result, "ok": not bad}
    print(f"[tool] {name} {args} -> {'FAILED: ' if bad else ''}{result}")
    try:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        with open(config.DATA_DIR / "tool-calls.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    except OSError:
        pass  # a log that cannot be written must never stop a task


def log_refusal(question: str, why: str) -> None:
    # the question itself can hold typed text, so only its first word ("Type", "Press", "Close") is kept
    log_call("yes/no", {"action": (question or "?").split(" ", 1)[0]}, why, True)
