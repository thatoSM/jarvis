"""The scorecard over the evening of 25 December (19:02 to 20:05; words changed, this repository is public): first as it was, then
with the code in this folder.

    python tests/scorecard_replay.py

A failure of that evening counts as mended only when this code passes its replay (tests/night_1225.py: the real guards, a fake PC).
What Google's model or Windows did wrong cannot be replayed here, so it stays counted: a FAIL below can be the honest answer."""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace as NS

TESTS = Path(__file__).resolve().parent
sys.path[:0] = [str(TESTS.parent), str(TESTS)]
import night_1225  # noqa: E402  (fake SDK and sound library first)
import test_live_followup_countdown as countdown  # noqa: E402
import test_live as tl  # noqa: E402
from jarvis import live, scorecard  # noqa: E402

EVENING = TESTS / "scorecard_1225"
WINDOW = 30.0  # the setting on that evening


def stays_open_after_a_job() -> bool:
    """19:42: a job was done, the model tried to end, and 8 s later the line was closed on a 30 s setting."""
    case = countdown.Countdown("test_line_stays_open_about_30_seconds_after_playback_ends")
    case.setUp()
    try:
        asked, sound, last = case.answer("Go to the tab so I can see.", "Here it is.")
        job = tl.msg(tool_call=NS(function_calls=[NS(name="set_timer", args={"minutes": 60}, id="0")]))  # a job: a tool that does something
        end = tl.msg(tool_call=NS(function_calls=[NS(name="conversation_control", args={"action": "end"}, id="1")]))
        _n, seconds = case.run_session([[asked, job, end, sound, last]])
    finally:
        case.doCleanups()
    return seconds > 20 + WINDOW - 2  # his voice plays for 20 s


def holds_while_you_talk(quiet: float) -> bool:
    """The time ran out `quiet` seconds after your voice was last heard."""
    return live.LiveSession._still_speaking(None, NS(locked=False, last_voice_at=100.0, spoke_at=100.0, held_for_speech=None), 100.0 + quiet)


def on_this_code(traces, corrections, lines):
    """The same evening, with what this code now does right put right."""
    passed, _timed = night_1225.run(repeat=1)
    mended = set()
    for row in traces:
        if passed.get(row.get("replay")):
            mended.add(row["heard"])
            row["ending"] = row.get("becomes", "done")
            row["tools"] = [t if t["status"] == "ok" else {**t, "status": "ok", "reason": ""} for t in row["tools"]]
            if row["ending"] == "done":
                row["said"] = row["said"] or "Done."
    corrections = [c for c in corrections if c["about"] not in mended]
    after_job, out = stays_open_after_a_job(), []
    for line in lines:
        heard = scorecard._HEARD.search(line)
        quiet = float(heard[1]) if heard else WINDOW
        if quiet < WINDOW and (holds_while_you_talk(quiet) or after_job):  # it would have waited its full time
            line = line.replace(f"last heard {heard[1]} s", f"last heard {WINDOW} s")
        out.append(line)
    return traces, corrections, out


def cards():
    before = scorecard.read(EVENING, EVENING)[:3]
    old = scorecard.score(*before, WINDOW)
    return old, scorecard.score(*on_this_code(*json.loads(json.dumps(before))), WINDOW)


if __name__ == "__main__":
    old, new = cards()
    text = (scorecard.report(old, "25 December 2026, 19:02 to 20:05, as it was") + "\n\n---\n\n"
            + scorecard.report(new, "The same evening replayed with this code"))
    print(text)
    if summary := os.getenv("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as f:  # the 10 points come first
            f.write(text)
