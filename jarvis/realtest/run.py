"""Runs the 80 requests. Each is spoken by a second Piper voice straight into Gemini Live (the real path: transcripts, tool
calls, yes/no permission, one answer), with the real tools on real apps. Then the PC is checked and tidied."""
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import numpy as np

from .. import config, confirm, geminilog, localcmd, overlay, request, screenread, speakerid, stopflag
from ..pcbench import env
from ..pcbench.tracker import Tracker
from ..tools.apps import _window_of
from ..winproc import NO_WINDOW
from . import cases as case_list
from . import score
from .cases import CASES, maths_page
from .noise import NOISE_CASES, TV
from .unseen import UNSEEN

CHUNK = 2048  # samples per message, as the real microphone sends them
_OUTAGE = re.compile(r"\b503\b|\bUNAVAILABLE\b|overloaded|GOOGLE DOWN|opening handshake", re.I)
FRONT_WAIT = 20.0  # seconds for the test browser window to show and come to the front
RETRY_WAITS = (30.0, 60.0, 120.0)  # seconds before each new try of the requests that could not be checked


class CouldNotCheck(Exception):
    """The test page cannot be seen properly: nothing about Jarvis can be judged from it."""
MATHS = ("<!doctype html><title>Jarvis test maths jarvis-test</title><body style='font-size:28px'><p>Question. The function f has "
         "domain [-4, 0] and range [1, 6].</p><p>g(x) = -3 f(x + 3) + 3</p><p>Find the domain and the range of g.</p></body>")


NOISE_AFTER = 1.2  # seconds of quiet before the noise: Google has to know you have finished
TURN_GAP, TURN_WAIT = 2.0, 30.0  # quiet after his answer before the next request; the longest to wait for one


class SpokenSource:
    """Stands in for the microphone: plays the clip in real time, then room silence. Waits while he is talking.
    With several clips, the next one is spoken when answered(n) says request n has had its answer."""

    def __init__(self, clip, muted, clock=time.monotonic, answered=lambda n: None, noise=None):
        self.noise = noise  # other people talking after your words are over (run.ps1 -Noise)
        self.clips = list(clip) if isinstance(clip, list) else [clip]
        self.clip, self.muted, self.clock, self.answered = self.clips[0], muted, clock, answered
        self.ended_at = None
        self._stop = threading.Event()
        self._thread = None

    def start(self, on_chunk):
        def run():
            at, n, over = 0, 1, None
            while not self._stop.is_set():
                time.sleep(CHUNK / 16000.0)
                if self.muted():
                    continue
                block = self.clip[at:at + CHUNK]
                at += CHUNK
                if len(block) < CHUNK:
                    over = over or self.clock()
                    self.ended_at = self.ended_at or self.clock()
                    if n < len(self.clips):
                        heard = self.answered(n)  # when his answer to request n came, or None
                        if (heard and self.clock() - heard >= TURN_GAP) or self.clock() - over >= TURN_WAIT:
                            self.clip, at, over, self.ended_at = self.clips[n], 0, None, None
                            n += 1
                    rest = np.zeros(CHUNK - len(block), np.int16)
                    late = -1 if over is None else self.clock() - over - NOISE_AFTER  # None: the next request has just begun
                    if self.noise is not None and len(self.noise) >= CHUNK and late >= 0:
                        start = int(late * 16000) % (len(self.noise) - CHUNK + 1)
                        rest = self.noise[start:start + len(rest)]
                    block = np.concatenate([block, rest])
                on_chunk(block.tobytes())
        self._thread = threading.Thread(target=run, daemon=True, name="realtest-mic")
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)


class Speakerless:
    """A player that makes no sound and keeps time, so the run does not talk over your room."""

    def __init__(self):
        self.until = 0.0

    def write(self, pcm):
        self.until = max(time.monotonic(), self.until) + len(pcm) / 48000.0

    def clear(self):
        self.until = 0.0

    def busy(self):
        return time.monotonic() < self.until

    def close(self):
        pass


class World:
    """What a case needs open, in a throw-away browser profile, and the cleanup of everything a case opened."""

    def __init__(self):
        self.folder = Path(tempfile.mkdtemp(prefix="jarvis-realtest-"))
        self.browsers = []
        self.profiles = 0
        self.window = None  # handle of the test browser window
        self.session = env.Session()

    def begin(self):
        self.session = env.Session()
        self.window = None  # only a request that opens a test page has one

    def page_problem(self):
        return env.page_problem(self.window) if self.window else ""

    def open_app(self, name, title):
        subprocess.Popen(["cmd", "/c", "start", "", name], creationflags=NO_WINDOW)
        deadline = time.monotonic() + 10
        while not env.has_window(title) and time.monotonic() < deadline:
            time.sleep(0.3)
        time.sleep(0.8)
        if name == "calc":  # WHY: a Calculator left showing an old answer must not pass the next check
            from .. import winfocus, winsearch
            if winfocus.focus(lambda t: t == "Calculator", wait=0.5):
                winsearch.press("esc")

    def keys(self, name):
        from .. import winsearch
        winsearch.press(name)
        time.sleep(1.0)

    def _browser_exe(self):
        # WHY Edge last: it signs a new profile in with your Windows account and covers the page with "syncing your data"
        for tail in (r"Google\Chrome\Application\chrome.exe", r"BraveSoftware\Brave-Browser\Application\brave.exe",
                     r"Microsoft\Edge\Application\msedge.exe"):
            for base in (os.environ.get(name, "") for name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")):
                if base and os.path.exists(os.path.join(base, tail)):
                    return os.path.join(base, tail)
        return shutil.which("chrome") or shutil.which("brave") or shutil.which("msedge")

    def _require_front(self):
        """WHY: the cases close tabs and click Send with an automatic yes. They may only ever do that on our own test pages."""
        from .. import winfocus

        def ours(title):
            return "jarvis-test" in title or env.PAGE_TITLE in title
        deadline = time.monotonic() + FRONT_WAIT  # a browser's first start with a new profile can be slow
        while env.IS_WIN and not winfocus.focus(ours, wait=1.0):
            if time.monotonic() < deadline:
                time.sleep(1.0)
                continue
            raise CouldNotCheck("the test browser window did not come to the front, so nothing was done in your browser")
        self.window = winfocus.front()

    def _show(self, files):
        exe = self._browser_exe()
        if not exe:
            raise RuntimeError("no Edge, Chrome or Brave found for a throw-away window")
        # its own profile, never used before: your tabs are never in it, and no old tabs or "Restore pages" come back
        profile = self.folder / f"profile-{self.profiles}"
        self.profiles += 1
        self.browsers.append(subprocess.Popen([exe, f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
                                               "--disable-sync", "--new-window", *files], creationflags=NO_WINDOW))
        time.sleep(3.0)

    def site(self, url):
        """A real website in the throw-away profile: never your own browser, tabs or sign-ins."""
        self._show([url])
        from .. import winfocus
        host = url.split("//", 1)[1].split("/")[0].removeprefix("www.").removeprefix("docs.").removeprefix("developer.").split(".")[0]
        words = {"python": "python", "mozilla": "mdn", "duckduckgo": "duckduckgo", "timeanddate": "timeanddate", "openstreetmap": "openstreetmap"}
        want = words.get(host, host)
        deadline = time.monotonic() + FRONT_WAIT
        while env.IS_WIN and not winfocus.focus(lambda t: want in t.lower().replace(" ", ""), wait=1.0):
            if time.monotonic() >= deadline:
                raise CouldNotCheck(f"{url} did not come to the front (no internet?), so nothing was done")
            time.sleep(1.0)
        self.window = None  # not one of our own test pages

    def browser(self, names):
        files = []
        for name in names:
            f = self.folder / f"{name}.html"
            f.write_text(f"<!doctype html><title>{name} jarvis-test</title><h1>{name}</h1>", encoding="utf-8")
            files.append(f.as_uri())
        self._show(files)  # the first one (Inbox) is the tab in front
        self._require_front()

    def page(self):
        f = self.folder / "page.html"
        f.write_text(env.PAGE_HTML, encoding="utf-8")
        self._show([f.as_uri()])
        self._require_front()

    def maths(self):
        f = self.folder / "maths.html"
        f.write_text(MATHS, encoding="utf-8")
        self._show([f.as_uri()])
        self._require_front()

    def close_new_tab(self, part):
        """Close exactly the tab that appeared during this request (and nothing when none did)."""
        before = case_list.tabs_before.pop(part, None)
        if before is None:
            return
        new = case_list.newly_opened(before, case_list.tabs_named(part))
        if not new:
            return
        from .. import uia, winfocus
        from ..localextra import send_keys
        hwnd, position = new
        # both checked before Ctrl+W, which would otherwise close one of your own tabs
        if winfocus.raise_window(hwnd) and uia.select_tab(hwnd, position):
            time.sleep(0.5)
            if part.lower() in env.foreground_title().lower() and winfocus.front() == hwnd:
                send_keys("ctrl+w")
                time.sleep(0.5)
                return
        print(f"(could not close the new {part} tab: please close it yourself)")

    def cleanup(self, opens=()):
        """Close what the request was meant to open and nothing else. Returns the titles of other new windows, left alone."""
        for process in self.browsers:  # our own throw-away browser profiles
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW) if env.IS_WIN else process.kill()
        if self.browsers:
            time.sleep(0.5)
        self.browsers = []
        left = self._close_windows(opens)
        if "Notepad" in opens:
            self._drop_saved_tabs()
        overlay.set_show_me(False)
        from ..tools import timers
        for entry in list(timers._timers.values()):
            entry["timer"].cancel()  # the ten-minute test timer must not ring later
        timers._timers.clear()
        if env.IS_WIN and env.foreground_title() == "Search":
            from .. import winsearch
            winsearch.press("esc")
        return left

    def _close_windows(self, opens):
        mine = _window_of(*[o for o in opens if not o.startswith("class:")])
        classes = {o[6:] for o in opens if o.startswith("class:")}
        left = []
        for hwnd, title, cls in env.windows():
            if hwnd in self.session.hwnds:
                continue  # it was there before this request
            if mine(title) or cls in classes:
                self._close(hwnd)
            elif title not in ("Search", "Program Manager") and not title.lower().startswith(("jarvis bar", "jarvis overlay", "jarvis can see", "jarvis sight")) and title.lower() != "tk":
                left.append(title)
        return left

    def _close(self, hwnd):
        import ctypes
        ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
        time.sleep(0.3)

    def _drop_saved_tabs(self):
        """Notepad keeps our test text as a saved tab: remove only the ones that appeared during this request."""
        folder = env.notepad_state_dir()
        for name in env.notepad_saved_tabs() - self.session.tabs:
            for f in (folder.glob(name[:-4] + "*") if folder else ()):
                try:
                    f.unlink()
                except OSError:
                    pass

    def close(self):
        self.cleanup()
        shutil.rmtree(self.folder, ignore_errors=True)


def run_case(case, clip, world, make_session, noise=None):
    """One request. make_session(source_factory, player_factory) -> a LiveSession wired like the real one."""
    lines, spoken_local, last = [], [], [None]
    source = []

    def answered(n):
        return last[0] if len(score.answers(lines)) >= n else None

    def source_factory(mic, muted):
        source.append(SpokenSource(clip, muted, answered=answered, noise=noise))
        return source[0]

    outage = []

    def say(text):
        print("   " + text)
        if not text.startswith(("Jarvis: ", "You: ")) and _OUTAGE.search(text):
            outage.append(text)
        if text.startswith("Jarvis: "):
            lines.append(text[8:])
            last[0] = time.monotonic()

    stopflag.clear()
    overlay.set_show_me(False)
    case_list.test_window = None
    earlier = set(threading.enumerate()) - {threading.current_thread()}  # a late failure of an earlier request is not this one's
    spare = []  # the backup reader answered for Google
    world.begin()
    error, left = "", []
    record = geminilog.record

    def note(where, why):  # the screen tool and the backup report their failures here
        if threading.current_thread() not in earlier:
            if _OUTAGE.search(why):
                outage.append(why)
            if why.startswith(screenread.GOOGLE_DOWN):
                spare.append(why)
        record(where, why)
    geminilog.record = note

    def reader(data):  # only for our own maths page: nothing of yours is ever written down
        _log_reader(case.id, data)
    screenread.on_read = reader if case.setup is maths_page else None
    sent = []  # the window each picture was cropped to

    def picture(jpeg, hwnd):
        sent.append(hwnd)
        _save_sent(case.id, jpeg)
    screenread.on_picture = picture if case.setup is maths_page else None
    log_call = request.log_call
    used = []  # "tool status" for the report

    def calls(name, args, result, bad):
        used.append(f"{name} {'not ok' if bad else 'ok'}")
        if name == "pc_read_screen" and "did not finish in" in result:  # Google never came back
            spare.append(result)
        log_call(name, args, result, bad)
    request.log_call = calls
    def look():
        problem = getattr(world, "page_problem", lambda: "")()
        if problem:
            raise CouldNotCheck(problem)
    tracker = None
    try:
        if case.setup:
            case.setup(world)
            case_list.test_window = getattr(world, "window", None)
        look()  # before a word is spoken
        if case.fresh:
            found = case_list.tabs_named(case.fresh)
            case_list.tabs_before[case.fresh] = None if found is None else {h: len(p) for h, p in found.items()}
        # a question nobody expects is answered "no", so a surprise can never be approved
        with Tracker((), case.answer if case.asks[1] else False, risky_ok=True, closes=case.closes) as tracker:
            live = make_session(source_factory, Speakerless)

            def local(answer):
                spoken_local.append(answer)
                lines.append(answer)
                last[0] = time.monotonic()
            live.say_local = local
            try:
                live.converse(None, say=say)
            except Exception as err:
                error = f"Live failed: {err}"
        answer = " ".join(score.answers(lines))
        look()  # and again before it is judged
        ok, evidence = case.check(answer)
        if ok is not None and case.setup is maths_page and (problem := wrong_picture(sent, world.window)):
            ok, evidence = False, problem
        if ok and case.then and spoken_local:
            ok, evidence = False, f"the local voice spoke while Live was connected: {spoken_local[0][:80]!r}"
        if not ok and case.setup is maths_page:
            _keep_picture(case.id)
    except CouldNotCheck as err:
        ok, evidence = None, f"could not check: {err}"
    except Exception as err:
        ok, evidence, tracker = False, f"the test itself failed: {type(err).__name__}: {err}", None
    finally:
        geminilog.record = record
        screenread.on_read = screenread.on_picture = None
        request.log_call = log_call
        if case.fresh:
            world.close_new_tab(case.fresh)
        left = world.cleanup(case.opens)
    ended = source[0].ended_at if source else None
    seconds = last[0] - ended if last[0] and ended else 0.0
    asked = len(tracker.questions) if tracker else 0
    unapproved = tracker.unapproved if tracker else []
    row = score.judge(case, None if ok is None else ok and not error, error or evidence, lines, asked, unapproved, seconds)
    row["left_open"] = left or []
    row["tools"] = ", ".join(used)[:200]
    row["unavailable"] = bool(spare) or (not row["correct"] and bool(outage or _OUTAGE.search(error)))
    return row


def retry_outages(rows, cases, again, sleep=time.sleep, room=lambda seconds: True):
    """What could not be checked (Google unavailable, page not visible) is tried again at the end of the run, up to 3 times."""
    for wait in RETRY_WAITS:
        waiting = [i for i, row in enumerate(rows) if score.left_out(row)]
        if not waiting or not room(wait + 20 * len(waiting)):
            return
        print(f"\n{len(waiting)} could not be checked: trying those again in {wait:g} s")
        sleep(wait)
        for i in waiting:
            rows[i] = again(next(c for c in cases if c.id == rows[i]["id"]))


def _log_reader(ident, data):
    """What the screen reader read and answered, so a wrong spoken number can be traced to the reader or to the voice."""
    try:
        folder = config.DATA_DIR / "realtest"
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / "screen-reader.log", "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {ident}\n  read: {data.get('transcript', '')!r}\n  answer: {data.get('answer', '')!r}\n")
    except OSError as err:
        print(f"(could not save what the reader said: {err})")


def wrong_picture(sent, window):
    """Why the picture that went to Google was not the test page, or ""."""
    if not env.IS_WIN:
        return ""
    if not sent:
        return "no picture of the screen was sent"
    if any(hwnd != window for hwnd in sent):
        return "the picture sent was not the test page (see the -sent.jpg beside this report)"
    return ""


def _save_sent(ident, jpeg):
    """Exactly what was sent, kept on this PC: only ever for our own test page requests."""
    try:
        folder = config.DATA_DIR / "realtest"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{ident}-sent.jpg").write_bytes(jpeg)
    except OSError as err:
        print(f"(could not save the picture sent: {err})")


def _keep_picture(ident):
    """The screen as it was when a screen question failed, kept on this PC only: it shows what was in the way."""
    if not env.IS_WIN:
        return
    try:
        from .. import screenread
        folder = config.DATA_DIR / "realtest"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{ident}.png").write_bytes(screenread._grab_local())
    except Exception as err:
        print(f"(could not save the picture: {err})")


def real_session(stt_transcribe):
    from ..live import LiveSession

    def make(source_factory, player_factory):
        live = LiveSession(source_factory=source_factory, player_factory=player_factory)
        live.local_handler = localcmd.try_local
        live.transcribe = stt_transcribe
        if config.SIGHT and config.PC_CONTROL:
            from ..main import make_sight
            live.sight_factory = make_sight
        return live
    return make


def clips(cases):
    """Each request as 16 kHz PCM, in a voice that is not Jarvis's own."""
    from ..humantest.audio import PEOPLE_VOICES, People
    people = People(config.DATA_DIR / "humantest" / "voices", names=PEOPLE_VOICES[:1])
    out = {}
    for case in cases:
        said = []
        for words in (case.say, *case.then):
            audio = np.asarray(people.say(words), np.float32)
            lead = np.zeros(8000, np.float32)
            said.append((np.clip(np.concatenate([lead, audio]), -1, 1) * 32767).astype(np.int16))
        out[case.id] = said if case.then else said[0]
    return out


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="80 spoken requests on your real PC, checked on the PC")
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--minutes", type=float, default=20.0, help="stop starting new requests so the run ends within this")
    ap.add_argument("--only", default="", help="comma list of case ids")
    ap.add_argument("--failed", action="store_true", help="one run of only the requests that failed in the last report")
    ap.add_argument("--unseen", action="store_true", help="10 apps and websites with no special code, 3 tasks each")
    ap.add_argument("--noise", action="store_true", help="20 long answers with a TV talking behind them")
    args = ap.parse_args(argv)
    every, name, need = (UNSEEN, "REPORT-UNSEEN.md", 25) if args.unseen else (CASES, "REPORT.md", 40)
    if args.noise:
        every, name, need = NOISE_CASES, "REPORT-NOISE.md", 19
    if args.failed:
        last = config.DATA_DIR / "realtest" / name
        ids = score.failed_ids(last.read_text(encoding="utf-8")) if last.exists() else []
        if not ids:
            print("Nothing to re-run: there is no report, or nothing failed in it. Run  .\\run.ps1 -Mode realtest")
            return 0
        args.only, args.runs = ",".join(ids), 1
    if not env.IS_WIN:
        print("realtest needs Windows: it opens real apps. The offline checks are tests/test_realtest.py.")
        return 2
    if not config.GEMINI_API_KEY:
        print("GEMINI_API_KEY is empty in .env: realtest talks to the real Gemini Live.")
        return 2
    chosen = [c for c in every if not args.only or c.id in args.only.split(",")]
    skipped = [c.id for c in chosen if any(not env.which(n) for n in c.needs)]
    chosen = [c for c in chosen if c.id not in skipped]
    print(f"{len(chosen)} requests, {args.runs} runs. Do not touch the mouse or keyboard. Close your own Notepad and Calculator first.")
    spoken = clips(chosen)
    noise = None
    if args.noise:
        heard = clips([case_list.Case("tv", " ".join(TV), None)])["tv"]
        noise = (heard * 0.5).astype(np.int16)  # a TV across the room, not someone at the microphone
    from ..stt import Transcriber
    stt = Transcriber()
    make = real_session(stt.transcribe)
    speakerid.current = lambda *_a, **_k: None  # the test voice is not yours: the speaker lock would ignore every request
    config.FOLLOWUP_SECONDS = 4.0  # the line closes 4 s after his answer, so the next request starts clean
    out = config.DATA_DIR / "realtest"
    out.mkdir(parents=True, exist_ok=True)
    report = out / name
    world, runs, late = World(), [], []
    began = time.monotonic()

    def room(seconds):
        return time.monotonic() - began + seconds < args.minutes * 60
    try:
        for n in range(args.runs):
            rows = []
            runs.append(rows)
            for i, case in enumerate(chosen, 1):
                if not room(30):
                    late += [c.id for c in chosen[i - 1:]]
                    print(f"\nThe {args.minutes:g} minute limit is reached: {len(chosen) - i + 1} requests were not run.")
                    break
                print(f"\n[run {n + 1}, {i}/{len(chosen)}] {case.say}")
                row = run_case(case, spoken[case.id], world, make, noise)
                rows.append(row)
                print(f"   -> {'ok' if row['correct'] else 'FAILED'} ({row['evidence']})")
                report.write_text(score.report(runs, skipped, late, need), encoding="utf-8")  # saved after every request
            retry_outages(rows, chosen, lambda case: run_case(case, spoken[case.id], world, make, noise), room=room)
            report.write_text(score.report(runs, skipped, late, need), encoding="utf-8")
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        world.close()
        confirm.set_confirmer(None)
    print("\n" + score.report(runs, skipped, late, need).split("\n| id")[0])
    print(f"Report: {report}")
    return 0 if not late and score.verdict(runs, need) == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
