"""`.\\run.ps1 -Mode scorecard`: is Jarvis good enough to stop working on? Four lines, each PASS or FAIL, from what really happened.

  no hang-ups          he ended a conversation and you had to call him back within 30 s, or you were talking when he ended it
  no false "done"      he said it was done and you told him it was not
  failed actions       fewer than 1 in 10
  no special phrasing  you had to ask for the same thing again after it did not work

It only reads: data\\traces.jsonl, data\\learned-corrections.jsonl and logs\\jarvis.log. Nothing leaves this PC. What was not recorded, or
happened too rarely to judge, is NOT ENOUGH DATA and never a PASS."""
import argparse
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as NS

from . import config, request
from .browser.lookup import _words as content_words

PASS, FAIL, SKIP = "PASS", "FAIL", "NOT ENOUGH DATA"
FEWEST = 20  # actions needed before the share of failures means anything
CALLED_BACK = 30.0  # seconds
NOT_ACTIONS = request.LOOKS | {"learn_correction"}
AGAIN = 120.0  # seconds in which asking for the same thing counts as asking again
_CANNOT = re.compile(r"\b(?:can't|cannot|couldn't|could not|didn't|did not)\b", re.I)  # in a simple command's own reply
_LOG = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (.*)$")
_HEARD = re.compile(r"closing on silence: speech last heard ([\d.]+) s before")


def _when(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S")


def _json_lines(path: Path) -> list:
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if path.exists() else []:
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue  # the last line of a file that was being written
    return rows


def hang_ups(lines, window: float) -> list:
    """[(when, why)] from the log's own lines. `window`: how long he promises to keep listening."""
    out, heard, over = [], None, None
    for line in lines:
        if not (m := _LOG.match(line)):
            continue
        at, text = _when(m[1]), m[2]
        if h := _HEARD.search(text):
            heard = float(h[1])
        elif "[live] conversation over (" in text:
            why = text.split("conversation over (", 1)[1].rstrip(")")
            kept = why.startswith("silence") and heard is not None and heard >= window  # he waited as long as he promised
            over = None if why == "stopped" or kept else at
            if why.startswith("silence") and heard is not None and heard < 1.0:
                out.append((at, "you were still talking"))
                over = None
            heard = None
        elif "[wake] result: woke_by" in text:
            if over is not None and (at - over).total_seconds() <= CALLED_BACK:
                out.append((over, f"you called him back {(at - over).total_seconds():.0f} s later"))
            over = None
    return out


def requests(traces) -> list:
    """One entry per thing you asked for, in order. A simple command is traced twice (by the PC, then by Live): kept once."""
    out = []
    for row in sorted(traces, key=lambda r: r["time"]):
        at, tools = _when(row["time"]), row.get("tools") or []
        local = "local command" in row.get("path", "")
        if not local and not tools and out and out[-1].local and (at - out[-1].at).total_seconds() < 15 \
                and row["heard"].endswith(out[-1].heard):
            continue
        out.append(NS(at=at, heard=row["heard"], said=row.get("said") or "", local=local, corrected=False,
                      action=local or any(t["tool"] not in NOT_ACTIONS for t in tools),
                      repeated=False,
                      declined=any(t["reason"] in ("user_no", "stopped", "cancelled") for t in tools),
                      ending="failed" if local and _CANNOT.search(row.get("said") or "") else row.get("ending", "")))
    return out


def mark_corrections(asked, corrections) -> None:
    """Each correction belongs to the newest request before it: the one it names, else the one just before."""
    for c in corrections:
        before = [r for r in asked if r.at < _when(c["time"]) and r.heard != c.get("heard")]
        named = [r for r in before if c.get("about") and r.heard == c["about"]]
        if found := (named or before)[-1:]:
            found[0].corrected = True


def _same(new: str, old: str) -> bool:
    """The same thing asked for in the same or in other words: half of the shorter one's words, and any number in both."""
    mine, words = set(content_words(new)), set(content_words(old))
    numbers = [{w for w in group if re.search(r"\d", w)} for group in (mine, words)]
    return bool(mine and words) and numbers[0] == numbers[1] and 2 * len(mine & words) >= min(len(mine), len(words))


def asked_again(asked) -> list:
    """Requests that repeat the one before them, which had not worked."""
    out, old = [], None
    for r in asked:
        if (old and (old.corrected or old.declined or old.ending in ("failed", "asked"))
                and (r.at - old.at).total_seconds() <= AGAIN and _same(r.heard, old.heard)):
            old.repeated = True
            out.append(r)
        if r.action:
            old = r
    return out


def score(traces, corrections, lines, window: float = 30.0) -> list:
    """[(name, PASS / FAIL / NOT ENOUGH DATA, the count in words, [examples])]. `corrections` is None when none were ever recorded."""
    asked = requests(traces)
    mark_corrections(asked, corrections or [])
    again = asked_again(asked)
    actions = [r for r in asked if r.action]
    # a "no" is your choice, not a failure; asking for it again right away means it was not your choice
    failed = [r for r in actions if r.corrected or (r.ending == "failed" and (not r.declined or r.repeated))]
    false_done = [r for r in asked if r.corrected and r.ending in ("done", "answered") and r.action]
    hung = hang_ups(lines, window)
    enough = len(actions) >= FEWEST
    talks = sum("[wake] result: woke_by" in line for line in lines)

    def show(rows):
        return [f"{r.at:%d %b %H:%M:%S} {r.heard[:90]}" for r in rows]

    def none_allowed(count, measured):
        return FAIL if count else PASS if measured else SKIP
    return [
        ("No hang-ups", none_allowed(hung, enough and talks), f"{len(hung)} in {talks} conversations", [f"{at:%d %b %H:%M:%S} {why}" for at, why in hung]),
        ('No false "done"', none_allowed(false_done, enough and corrections is not None),
         f"{len(false_done)} in {len(actions)} actions" + ("" if corrections is not None else ' (no correction was ever recorded: say "that was wrong" once when it is, so this can be judged)'), show(false_done)),
        ("Under 1 in 10 actions fail", SKIP if not enough else PASS if 10 * len(failed) < len(actions) else FAIL,
         f"{len(failed)} of {len(actions)}", show(failed)),
        ("No special phrasing", none_allowed(again, enough), f"you asked again {len(again)} times", show(again)),
    ]


def verdict(rows) -> str:
    states = [row[1] for row in rows]
    return FAIL if FAIL in states else SKIP if SKIP in states else PASS


def report(rows, title: str) -> str:
    out = [f"# Scorecard: {verdict(rows)}", "", title, "", "| check | result | count |", "|---|---|---|"]
    out += [f"| {name} | {state} | {count} |" for name, state, count, _ in rows] + [""]
    for name, _state, _count, examples in rows:
        out += [f"## {name}", ""] + [f"- {e}" for e in examples] + [""] if examples else []
    return "\n".join(out)


def read(data: Path, logs: Path, since: datetime = None):
    """(traces, corrections or None, log lines, since). Without `since`: the 24 hours up to your last request."""
    traces = _json_lines(data / "traces-old.jsonl") + _json_lines(data / "traces.jsonl")
    if since is None and traces:
        since = _when(max(t["time"] for t in traces)) - timedelta(hours=24)
    kept = f"{since:%Y-%m-%d %H:%M:%S}" if since else ""
    path = data / "learned-corrections.jsonl"
    corrections = [c for c in _json_lines(path) if c["time"] >= kept] if path.exists() else None
    lines = [line for file in sorted(logs.glob("jarvis.log*"), reverse=True)  # .3 is the oldest
             for line in file.read_text(encoding="utf-8", errors="replace").splitlines() if line[:19] >= kept and line[:2] == "20"]
    return [t for t in traces if t["time"] >= kept], corrections, lines, since


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m jarvis.scorecard")
    parser.add_argument("--since", help='only count from here on, e.g. "2026-12-26 18:00" (default: the 24 hours up to your last request)')
    parser.add_argument("--data", type=Path, default=Path(config.DATA_DIR))
    parser.add_argument("--logs", type=Path, default=config.ROOT / "logs")
    args = parser.parse_args(argv)
    since = datetime.fromisoformat(args.since) if args.since else None
    traces, corrections, lines, since = read(args.data, args.logs, since)
    if not traces:
        print("Nothing recorded in that time, so there is nothing to score.")
        return 1
    window = config.LIVE_FOLLOWUP_SECONDS if config.FOLLOWUP_SECONDS == config.FOLLOWUP_DEFAULT else config.FOLLOWUP_SECONDS
    rows = score(traces, corrections, lines, window)
    text = report(rows, f"{since:%d %b %Y %H:%M} to {traces[-1]['time']}")
    print(text)
    out = args.data / "SCORECARD.md"
    out.write_text(text + "\n", encoding="utf-8")
    print(f"Report: {out}")
    return 0 if verdict(rows) == PASS else 1


if __name__ == "__main__":
    sys.exit(main())
