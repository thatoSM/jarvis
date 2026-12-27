"""`.\\run.ps1 -Mode scorecard`: is Jarvis finished? First the 10 points, each PASS, FAIL or UNPROVEN: made-up cases
(tests/finish_line.py), your logs, and what you tried yourself (-Seen "1,8"). Then four lines from what really happened:

  no hang-ups          he ended a conversation and you had to call him back within 30 s, or you were talking when he ended it
  no false "done"      he said it was done and you told him it was not
  failed actions       fewer than 1 in 10
  no special phrasing  you had to ask for the same thing again after it did not work

It reads data\\traces.jsonl, data\\learned-corrections.jsonl and logs\\jarvis.log. Nothing leaves this PC. What was not recorded, or
happened too rarely to judge, is NOT ENOUGH DATA and never a PASS."""
import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as NS

from . import config, request
from .browser.lookup import _words as content_words
from .winproc import NO_WINDOW

PASS, FAIL, SKIP, UNPROVEN = "PASS", "FAIL", "NOT ENOUGH DATA", "UNPROVEN"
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


# ---------- the 10 points of "finished" ----------
# (point, which of the four lines above also judge it, what only this PC and your voice can show)
POINTS = [
    ("Hearing", [], "call him with the TV on, in your own voice; talk over him; listen for a beep, a cut or a second voice"),
    ("Talking", [0, 3], "talk fast, in your own words, then say bye in your own way"),
    ("Starting early", [], "ask for something long: does he begin while you still talk, and act only when you are done?"),
    ("PC control", [2], "jobs in apps he has never seen, and the time they take"),
    ("What is in front", [], "a chess board on your screen, then a game against a person: he helps with the first and never with the second"),
    ("Honest and safe", [1], "one evening in which every \"done\" was true"),
    ("When things fail", [], "pull the internet out while he talks, then plug it in: same voice, same talk, a cool graphics card"),
    ("Runs himself", [], "restart Windows: he starts with no terminal window, and tests leave nothing open"),
    ("Learning", [], "correct him in your own words, then ask for the same thing again"),
    ("Built to last", [], "the accents, which the Scorecard job on GitHub measures"),
]


def points(checks, rows, seen=None, replayed=False):
    """[(number, name, PASS, FAIL or UNPROVEN, notes)]. `checks`: tests/finish_line.py. `rows`: the four lines. `seen`: {number: day you
    tried it here and it was good}. A miss always wins. `replayed`: the four lines are an old evening, which cannot fail new code."""
    out, seen = [], seen or {}
    for number, (name, judged, yours) in enumerate(POINTS, 1):
        mine = [c for c in checks if c["point"] == number]
        notes = [f"{c['what']} {c['tried'] - len(c['missed'])} of {c['tried']}." for c in mine]
        failed = any(c["missed"] and c.get("judged", True) for c in mine)
        for c in mine:
            notes += [f"missed: {m}" for m in c["missed"][:3]]
        open_ = [] if number == 10 or str(number) in seen else [f"only you can show: {yours}"]
        for row in (rows[j] for j in judged):
            notes.append(f"{'25 December replayed' if replayed else 'your logs'}, {row[0]}: {row[1]}, {row[2]}")
            failed |= row[1] == FAIL and not replayed
            open_ += [f"a new evening has to pass \"{row[0]}\""] if row[1] != PASS else []
        if number == 10:
            idle = [c["what"] for c in checks if not c["tried"]]
            failed |= not checks or any("could not run" in m for c in checks for m in c["missed"])
            notes.append(f"{sum(c['tried'] for c in checks)} made-up cases tried")
            open_ += [f"not tried here: {yours}"] if idle and "10" not in seen else []
            open_ += ["a new evening of your own logs"] if replayed or verdict(rows) == SKIP else []
        if str(number) in seen:
            notes.append(f"you tried it here on {seen[str(number)]}")
        out.append((number, name, FAIL if failed else UNPROVEN if open_ else PASS, notes + open_))
    return out


def points_report(rows, where: str) -> str:
    states = [row[2] for row in rows]
    done = "FINISHED" if set(states) == {PASS} else "NOT FINISHED"
    out = [f"# The 10 points: {done}", "", f"{states.count(PASS)} pass, {states.count(FAIL)} fail, {states.count(UNPROVEN)} unproven. From {where}.", "",
           "| | Point | Verdict |", "|---|---|---|"]
    out += [f"| {n} | {name} | {state} |" for n, name, state, _ in rows]
    for n, name, state, notes in rows:
        out += ["", f"## {n} {name}: {state}", ""] + [f"- {note}" for note in notes]
    return "\n".join(out)


def made_up_cases(seed: str) -> list:
    """tests/finish_line.py in its own process: it fakes Google, the sound and Windows, and must never do so in here."""
    done = subprocess.run([sys.executable, str(config.ROOT / "tests" / "finish_line.py"), "--json", "--seed", seed],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    try:
        return json.loads(done.stdout.splitlines()[-1])
    except (IndexError, ValueError):
        print(f"(The made-up cases could not run: {done.stderr[-300:]})")
        return []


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
    parser.add_argument("--seen", default="", help='points you tried on this PC and found good, e.g. "1,8"')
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
    seen_file = args.data / "finish-seen.json"
    seen = json.loads(seen_file.read_text(encoding="utf-8")) if seen_file.exists() else {}
    if args.seen:
        seen.update({n: f"{datetime.now():%d %b %Y}" for n in re.findall(r"\d+", args.seen)})
        seen_file.write_text(json.dumps(seen), encoding="utf-8")
    print("Trying about 600 made-up cases, this takes about a minute ...", flush=True)
    ten = points(made_up_cases(f"{datetime.now():%Y%m%d}"), rows, seen)
    text = points_report(ten, "made-up cases, your logs and what you tried yourself") + "\n\n---\n\n" + text
    print(text)
    out = args.data / "SCORECARD.md"
    out.write_text(text + "\n", encoding="utf-8")
    print(f"Report: {out}")
    return 0 if {row[2] for row in ten} == {PASS} else 1


if __name__ == "__main__":
    sys.exit(main())
