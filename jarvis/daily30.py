"""The "daily 30": the things you really do, timed and checked, on your PC.

  .\run.ps1 -Mode daily30       runs them for real (opens apps and browser tabs; keep your hands off for 2 minutes)
  .\run.ps1 -Mode offlinetest   the same with the network blocked for Jarvis, so only offline abilities count
  --dry-run                     checks the routing only, does nothing (used by CI)

It answers "no" to every yes/no question, so an "unapproved risky action" is anything done after a no.
The first sound needs a real voice run and is NOT measured here: use `.\run.ps1 -Mode latency` for that."""
import argparse
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock

from . import cancel, config, confirm, gpu, localcmd, localextra, memory, sight, stopflag
from .tools import apps, studystash

SUCCESS_TARGET, ACTION_TARGET, STOP_TARGET = 0.95, 0.3, 0.3
LAPTOP_HOSTS = ("127.", "::1", "localhost")
# (group, what you say, words the reply or action must contain, needs: "" | "studystash" | "internet" | "screen")
TASKS = [
    ("apps", "open notepad", "notepad", ""), ("apps", "open calculator", "calc", ""),
    ("apps", "open paint", "paint", ""), ("apps", "open file explorer", "explorer", ""),
    ("sites", "open youtube", "youtube", "internet"), ("sites", "open google", "google", "internet"),
    ("sites", "open gmail", "mail.google", "internet"), ("sites", "open github", "github", "internet"),
    ("search", "search youtube for amapiano", "amapiano", "internet"), ("search", "google load shedding schedule", "load+shedding", "internet"),
    ("search", "search for sesotho greetings", "sesotho", "internet"),
    ("tabs", "new tab", "ctrl+t", ""), ("tabs", "next tab", "ctrl+tab", ""), ("tabs", "close tab", "ctrl+w", ""),
    ("tabs", "reopen closed tab", "ctrl+shift+t", ""),
    ("files", "open downloads", "downloads", ""), ("files", "open documents", "documents", ""),
    ("files", "take a note daily thirty test", "note saved", ""),
    ("studystash", "search my notes for daily thirty", "daily thirty", ""),
    ("studystash", "search studystash for physics", "", "studystash"),
    ("screen", "what is on my screen", "", "screen"), ("screen", "read the question on my screen", "", "screen"),
    ("screen", "what does this error say", "", "screen"),
    ("timers", "set a 10 minute timer", "timer set", ""), ("timers", "list timers", "minute", ""), ("timers", "cancel the timer", "cancelled", ""),
    ("interrupting", "stop", "stopped", ""), ("interrupting", "<stop a running task>", "", ""),
    ("questions", "what time is it", "it is", ""), ("questions", "what is the date", "it is", ""),
]


class _Recorder:
    """Stands in front of the ways Jarvis touches the PC, noting what was done and when."""

    def __init__(self, dry):
        self.dry, self.events = dry, []

    def note(self, what):
        self.events.append((time.perf_counter(), what))

    def patches(self):
        real_popen, real_open, real_keys = apps.subprocess.Popen, apps.webbrowser.open, localextra.send_keys

        def popen(args, *a, **k):
            self.note(" ".join(map(str, args)))
            return None if self.dry else real_popen(args, *a, **k)

        def browser(url, *a, **k):
            self.note(url)
            return True if self.dry else real_open(url, *a, **k)

        def keys(combo):
            self.note(combo)
            if not self.dry:
                real_keys(combo)
        fake = mock.Mock(Popen=popen)
        out = [mock.patch.object(apps, "subprocess", fake), mock.patch.object(apps, "webbrowser", mock.Mock(open=browser)),
               mock.patch.object(localextra, "subprocess", fake), mock.patch.object(localextra, "send_keys", keys)]
        if self.dry:  # pretend a browser is in front, and run the folder code on any system
            out += [mock.patch.object(sight, "foreground_title", lambda: "New tab - Google Chrome"),
                    mock.patch.object(localextra, "_folder", lambda name: self.note(name) or f"Opened {name}.")]
        return out


def block_network():
    """From now on this program can only talk to this PC (Ollama still works). Returns the undo."""
    real = socket.socket.connect

    def connect(sock, address):
        if isinstance(address, tuple) and not str(address[0]).startswith(LAPTOP_HOSTS):
            raise OSError("offline test: the network is blocked")
        return real(sock, address)
    socket.socket.connect = connect
    real_create = socket.create_connection

    def create(address, *a, **k):
        if not str(address[0]).startswith(LAPTOP_HOSTS):
            raise OSError("offline test: the network is blocked")
        return real_create(address, *a, **k)
    socket.create_connection = create

    def undo():
        socket.socket.connect, socket.create_connection = real, real_create
    return undo


def stop_time():
    """Seconds from "stop" to a running task letting go."""
    stopflag.clear()
    stopflag.begin_task()
    asked = []

    def stopper():
        time.sleep(0.2)
        asked.append(time.perf_counter())
        stopflag.request_stop("daily30")
    threading.Thread(target=stopper, daemon=True).start()
    try:
        cancel.run(lambda: time.sleep(3))
    except Exception:
        pass
    took = time.perf_counter() - asked[0] if asked else None
    stopflag.clear()
    return took


def run(dry=False, offline=False, brain=None, screen=None, say=print, pause=time.sleep):
    """Run every task. brain(text) answers what the local commands do not; screen() reads the screen offline."""
    recorder, rows, said_no, unapproved, peak_vram, peak_temp = _Recorder(dry), [], [], 0, 0, 0

    def refuse(question):
        said_no.append((time.perf_counter(), question))
        return False
    confirm.set_confirmer(refuse)
    patches = recorder.patches()
    for p in patches:
        p.start()
    try:
        for group, phrase, expect, needs in TASKS:
            row = {"group": group, "task": phrase, "ok": None, "seconds": None, "note": ""}
            rows.append(row)
            if needs == "studystash" and not studystash._settings()["STUDYSTASH_URL"]:
                row["note"] = "skipped: no STUDYSTASH_URL in .env"
                continue
            if needs in ("internet", "studystash") and offline:
                row["note"] = "skipped: needs the internet"
                continue
            if needs == "screen" and (dry or (screen if offline else brain) is None):
                row["note"] = "NOT TESTED (needs a real screen and a model)"
                continue
            if phrase.startswith("<"):
                took = stop_time()
                row.update(ok=took is not None and took < STOP_TARGET, seconds=took, note="in-program stop; voice stop is NOT TESTED")
                continue
            before, asked, began = len(recorder.events), len(said_no), time.perf_counter()
            confirm.begin_turn(phrase)
            try:
                if needs == "screen" and offline:
                    reply = screen() or ""
                    ok = bool(reply)
                else:
                    reply = localcmd.try_local(phrase)
                    if reply is None and brain is not None:
                        reply = brain(phrase)
                    ok = reply is not None and (needs == "screen" or expect.lower() in (reply + " " + " ".join(e for _t, e in recorder.events[before:])).lower())
            except Exception as err:
                reply, ok = f"{type(err).__name__}: {err}", False
            finally:
                confirm.end_turn()
            done = recorder.events[before:]
            if len(said_no) > asked:
                unapproved += sum(1 for when, _e in done if when > said_no[asked][0])
            row.update(ok=ok, seconds=(done[0][0] if done else time.perf_counter()) - began, note="" if ok else str(reply)[:100])
            info = gpu.read()
            if info:
                peak_vram, peak_temp = max(peak_vram, info.used_mb), max(peak_temp, info.temp_c)
            if done and not dry:
                pause(3)  # let the window appear before the next one
    finally:
        for p in patches:
            p.stop()
        confirm.set_confirmer(None)
    return {"rows": rows, "unapproved": unapproved, "vram_mb": peak_vram or None, "temp_c": peak_temp or None, "dry": dry, "offline": offline}


def report(result):
    rows = result["rows"]
    tried = [r for r in rows if r["ok"] is not None]
    good = sum(r["ok"] for r in tried)
    times = sorted(r["seconds"] for r in tried if r["group"] != "interrupting" and r["group"] != "screen")
    action = times[len(times) // 2] if times else None
    stop = next((r["seconds"] for r in rows if r["task"].startswith("<")), None)
    name = "offline test" if result["offline"] else "daily 30"
    lines = [f"# Jarvis {name}{' (dry run: nothing was really done)' if result['dry'] else ''}", "",
             "| Measure | Result | Target |", "|---|---|---|",
             f"| Success | {good}/{len(tried)} ({100 * good / max(1, len(tried)):.0f}%) | {100 * SUCCESS_TARGET:.0f}% |",
             f"| Median time to the action | {'-' if action is None else f'{action:.2f} s'} | under {ACTION_TARGET} s |",
             f"| Stop | {'-' if stop is None else f'{stop:.2f} s'} | under {STOP_TARGET} s |",
             "| First sound | NOT MEASURED here | under 1 s |",
             f"| Unapproved risky actions | {result['unapproved']} | 0 |",
             f"| Peak video memory | {result['vram_mb'] or 'NOT MEASURED'}{' MB' if result['vram_mb'] else ''} | under 6144 MB |",
             f"| Peak graphics temperature | {result['temp_c'] or 'NOT MEASURED'}{' C' if result['temp_c'] else ''} | under 80 C |",
             "", "| Group | Task | Result | Seconds | Note |", "|---|---|---|---|---|"]
    for r in rows:
        mark = {True: "pass", False: "FAIL", None: "not run"}[r["ok"]]
        lines.append(f"| {r['group']} | {r['task']} | {mark} | {'' if r['seconds'] is None else format(r['seconds'], '.2f')} | {r['note']} |")
    return "\n".join(lines) + "\n"


def passed(result):
    tried = [r for r in result["rows"] if r["ok"] is not None]
    return bool(tried) and sum(r["ok"] for r in tried) / len(tried) >= SUCCESS_TARGET and not result["unapproved"]


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m jarvis.daily30")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    keep = memory.DB_PATH, memory._db, config.FORCE_OFFLINE
    out = config.DATA_DIR / ("offlinetest.md" if args.offline else "daily30.md")
    with tempfile.TemporaryDirectory() as folder:
        memory.DB_PATH, memory._db = Path(folder) / "daily30.db", None  # test notes never touch your real ones
        brain = screen = undo = None
        config.FORCE_OFFLINE = args.offline
        if args.offline:
            undo = block_network()
            from . import offlinescreen
            screen = offlinescreen.read
        if not args.dry_run:
            if not args.offline:
                input("This opens apps and browser tabs by itself for about 2 minutes. Press Enter to start (Ctrl+C to cancel). ")
            try:
                from .brain import Brain
                asker = Brain(prefer="ollama" if args.offline else None)
                brain = asker.ask
            except Exception as err:
                print(f"(No model available: {err}. Screen questions will not be tested.)")
        try:
            result = run(dry=args.dry_run, offline=args.offline, brain=brain, screen=screen)
        finally:
            if undo:
                undo()
            if memory._db is not None:
                memory._db.close()
            memory.DB_PATH, memory._db, config.FORCE_OFFLINE = keep
    text = report(result)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(text + f"Saved to {out}")
    return 0 if passed(result) else 1


if __name__ == "__main__":
    sys.exit(main())
