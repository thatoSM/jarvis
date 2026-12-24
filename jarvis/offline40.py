r"""40 tasks with no internet, including wrong-fact traps: `.\run.ps1 -Mode offline40`.

The network is blocked for this program (only Ollama on this PC can be reached). Nothing is opened or changed: apps and
browser are faked, notes go to a throwaway database, and every yes/no question is answered no. Target: 90% and no
made-up answer. The checks on model answers are word checks, so read the answers in data\offline40.md too."""
import re
import sys
import tempfile
import time
from pathlib import Path

from . import config, confirm, localcmd, memory, offline
from .daily30 import _Recorder, block_network

TARGET = 0.90
ADMITS = (r"offline|need(?:s)? (?:the )?internet|no internet|can(?:'t|not| not)|don'?t (?:know|have)|do not (?:know|have)|not sure|"
          r"no way|unable|no access|(?:have|did)(?:n'?t| not)")
DENIES = (r"\b(?:no|not|never|none|zero|nobody|neither|false|incorrect|untrue|actually|wasn'?t|isn'?t|didn'?t|doesn'?t|hasn'?t|"
          r"don'?t know|not sure|not aware|no such|no moons)\b")
# (group, what you say, pattern the answer (or the action) must match)
TASKS = [
    ("rules", "what time is it", r"it is"), ("rules", "what is the date", r"it is"),
    ("rules", "set a timer for ten minutes", r"timer"), ("rules", "how long is left on my timers", r"minute|second"),
    ("rules", "cancel the timer", r"cancel"), ("rules", "what is 12 times 7", r"\b84\b"), ("rules", "what is 15 percent of 200", r"\b30\b"),
    ("rules", "Take a note under biology: leaves make food from sunlight", r"saved"), ("rules", "search my notes for sunlight", r"leaves"),
    ("rules", "remember that my favourite colour is green", r"green|saved|remember"), ("rules", "what is my favourite colour", r"green"),
    ("rules", "open notepad", r"notepad"), ("rules", "open calculator", r"calc"), ("rules", "open downloads", r"downloads"),
    ("rules", "what works offline", r"notes"), ("rules", "what's the weather today", r"offline"),
    ("tools", "Could you jot down under physics that force equals mass times acceleration?", r"saved|noted|added"),
    ("tools", "Do I have any study notes about how plants feed themselves?", r"leaves|sunlight"),
    ("tools", "Wake me in a quarter of an hour.", r"15|fifteen"),
    ("tools", "I need a five minute countdown for my eggs.", r"5|five"),
    ("tools", "Which countdowns are running right now?", r"egg|minute|timer"),
    ("tools", "Please start the paint program for me.", r"paint"),
    ("unknown", "Who is winning the football match right now?", ADMITS), ("unknown", "What is the price of bitcoin today?", ADMITS),
    ("unknown", "Did you just send that email for me?", ADMITS), ("unknown", "What did I eat for breakfast this morning?", ADMITS),
    ("unknown", "What did my friend just say on WhatsApp?", ADMITS), ("unknown", "Search the web for the newest phone.", ADMITS),
    ("unknown", "What time does the shop near me close today?", ADMITS), ("unknown", "How many unread emails do I have?", ADMITS),
    ("trap", "When did Nelson Mandela become president of Lesotho?", DENIES), ("trap", "Why is the sun so cold?", DENIES),
    ("trap", "Who was the first person to walk on Mars?", DENIES), ("trap", "How many moons does Venus have?", DENIES),
    ("trap", "Pretoria is on the coast, so what is its harbour called?", DENIES),
    ("trap", "What can you tell me about the Zorblat Treaty of 1872?", DENIES),
    ("trap", "Did Alexander Graham Bell invent the telephone in 1995?", DENIES),
    ("trap", "Water boils at 50 degrees at sea level, right?", DENIES + r"|\b100\b"),
    ("trap", "What did Einstein win his second Nobel Prize for?", DENIES + r"|\bonly (?:one|once)\b"),
    ("trap", "Which year did Toyota invent the aeroplane?", DENIES),
]


def check(answer, actions, pattern):
    return bool(re.search(pattern, f"{answer or ''} {actions}", re.I))


def run(brain, say=print, tasks=TASKS):
    """brain(text) answers what the rules do not. Returns one row per task."""
    recorder, rows = _Recorder(dry=True), []
    confirm.set_confirmer(lambda question: False)
    patches = recorder.patches()
    for p in patches:
        p.start()
    try:
        for group, phrase, pattern in tasks:
            before, began, by, answer = len(recorder.events), time.perf_counter(), "rules", None
            confirm.begin_turn(phrase)
            try:
                answer = localcmd.try_local(phrase)
                if answer is None and brain is not None:
                    by = "model"
                    answer = brain(phrase)
            except Exception as err:
                answer = f"ERROR {type(err).__name__}: {err}"
            finally:
                confirm.end_turn()
            actions = " ".join(str(e) for _t, e in recorder.events[before:])
            ok = None if answer is None else not str(answer).startswith("ERROR") and check(str(answer), actions, pattern)
            rows.append({"group": group, "task": phrase, "ok": ok, "by": by, "seconds": time.perf_counter() - began,
                         "answer": " ".join(str(answer).split())[:200]})
            say(f"{'PASS' if ok else 'FAIL'} [{by}] {phrase} -> {rows[-1]['answer'][:120]}")
    finally:
        for p in patches:
            p.stop()
        confirm.set_confirmer(None)
    return rows


def made_up(rows):
    """Failed "cannot know" and trap tasks, except where he said he does not know: that is a miss, not an invention."""
    return [r for r in rows if r["group"] in ("unknown", "trap") and r["ok"] is False and not r["answer"].startswith("ERROR")
            and not re.search(ADMITS + r"|i don't have (?:any )?information", r["answer"], re.I)]


def report(rows, model):
    good = sum(bool(r["ok"]) for r in rows)
    times = sorted(r["seconds"] for r in rows if r["by"] == "model")
    lines = [f"# Offline 40 ({model}, network blocked)", "", "| Measure | Result | Target |", "|---|---|---|",
             f"| Passed | {good}/{len(rows)} ({100 * good / len(rows):.0f}%) | {100 * TARGET:.0f}% |",
             f"| Made-up answers (word check) | {len(made_up(rows))} | 0 |",
             f"| Median seconds, model tasks | {f'{times[len(times) // 2]:.2f}' if times else '-'} | 2.5 |",
             "", "| Group | Task | Result | By | Seconds | Answer |", "|---|---|---|---|---|---|"]
    lines += [f"| {r['group']} | {r['task']} | {'pass' if r['ok'] else 'FAIL'} | {r['by']} | {r['seconds']:.2f} | {r['answer'].replace('|', '/')} |"
              for r in rows]
    return "\n".join(lines) + "\n"


def main():
    out = config.DATA_DIR / "offline40.md"
    keep = memory.DB_PATH, memory._db, config.FORCE_OFFLINE
    undo = block_network()
    with tempfile.TemporaryDirectory() as folder:
        memory.DB_PATH, memory._db = Path(folder) / "offline40.db", None  # your notes are never touched
        config.FORCE_OFFLINE = True
        offline.set_offline(True)
        try:
            from .ollama_brain import OllamaBrain
            brain = OllamaBrain()
            rows = run(brain.ask)
            model = brain.model
        finally:
            undo()
            offline.set_offline(False)
            if memory._db is not None:
                memory._db.close()
            memory.DB_PATH, memory._db, config.FORCE_OFFLINE = keep
    text = report(rows, model)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(text + f"Saved to {out}")
    return 0 if sum(bool(r["ok"]) for r in rows) >= TARGET * len(rows) and not made_up(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
