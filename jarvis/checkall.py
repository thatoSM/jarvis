"""`.\run.ps1 -Mode checkall`: checks mic, wake word, Live (hears, answers, follow-up, stops), subtitles, screen reading and PC control,
and writes data\\CHECK.md with PASS, FAIL or NOT TESTED and the reason for each.

The rule that matters: NOTHING HEARD IS NEVER A PASS. If the microphone cannot hear a test tone, everything that depends on the
microphone is NOT TESTED (with the likely reason), not PASS and not FAIL.
Run it when the PC is idle and your documents are closed: it plays sounds and (PC control) takes over the mouse and keyboard for a minute."""
import contextlib
import json
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import identity, config

RATE = 16000
OUT = config.DATA_DIR / "CHECK.md"
PASS, FAIL, SKIP = "PASS", "FAIL", "NOT TESTED"
TONE_HZ = 1000
TONE_RATIO = 8.0  # the mic must hear the tone this many times louder (in that frequency band) than the quiet room


@dataclass
class Result:
    name: str
    status: str
    reason: str


# ---------- pure helpers (tested without any hardware) ----------
def band_energy(audio, hz=TONE_HZ, width=60.0, rate=RATE):
    """Energy of `audio` around `hz` (FFT bins within +-width Hz)."""
    x = np.asarray(audio, dtype=np.float32).reshape(-1)
    if len(x) < 512:
        return 0.0
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2
    freqs = np.fft.rfftfreq(len(x), 1.0 / rate)
    return float(spec[(freqs > hz - width) & (freqs < hz + width)].sum() / len(x))


def tone_heard(quiet, with_tone, hz=TONE_HZ):
    """(heard, ratio): did the recording made while the tone played contain the tone, compared with the quiet room?"""
    base = max(band_energy(quiet, hz), 1e-9)
    ratio = band_energy(with_tone, hz) / base
    return ratio >= TONE_RATIO, ratio


def why_not_heard(quiet, with_tone):
    """The likely reasons a mic did not hear a tone, from what the recordings look like. Never empty."""
    peak_q, peak_t = float(np.max(np.abs(quiet))) if len(quiet) else 0.0, float(np.max(np.abs(with_tone))) if len(with_tone) else 0.0
    if peak_t < 0.0005:
        return ("the microphone recorded silence: it may be muted (a privacy switch or Windows Settings > Privacy > Microphone), "
                "or this is the wrong input device (run .\\run.ps1 -Mode mic)")
    if peak_t < 0.01:
        return "the microphone is very quiet: raise the Windows input volume, or use another microphone (run .\\run.ps1 -Mode mic)"
    return ("the microphone works but did not hear the speakers: you may be wearing headphones, the speakers are muted or turned down, "
            "the output goes to another device, or the microphone's noise suppression removes the tone")


def render_question(question, options, size=(1100, 420)):
    """A picture of a question with options, like a quiz page (Pillow only), as JPEG bytes."""
    import io
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arial.ttf", 30)
    except OSError:
        font = ImageFont.load_default(size=30)
    y = 30
    for line in _wrap(question, 62):
        draw.text((40, y), line, fill="black", font=font)
        y += 44
    y += 20
    for i, opt in enumerate(options):
        draw.text((60, y), f"({'ABCD'[i]}) {opt}", fill="black", font=font)
        y += 44
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92)
    return buf.getvalue()


def _wrap(text, width):
    words, line, out = text.split(), "", []
    for w in words:
        if len(line) + len(w) + 1 > width:
            out.append(line)
            line = w
        else:
            line = (line + " " + w).strip()
    return out + [line]


def format_report(results, when=None):
    when = when or time.strftime("%Y-%m-%d %H:%M")
    counts = {s: sum(r.status == s for r in results) for s in (PASS, FAIL, SKIP)}
    lines = [f"# Jarvis check ({when})", "", f"{counts[PASS]} PASS, {counts[FAIL]} FAIL, {counts[SKIP]} NOT TESTED.",
             "NOT TESTED means nothing was proved either way. Close your documents before any test.", "",
             "| Check | Result | Why |", "|---|---|---|"]
    lines += [f"| {r.name} | **{r.status}** | {r.reason.replace('|', '/')} |" for r in results]
    return "\n".join(lines) + "\n"


def audio_problem(audio):
    """Why a recording cannot be trusted, or None. Real microphone audio is finite and between -1 and 1; anything else
    (NaN, huge numbers like 6e198 from an empty buffer) means the recording itself failed, so it proves nothing."""
    x = np.asarray(audio, dtype=np.float64).reshape(-1)
    if x.size == 0:
        return "the recording is empty"
    if not np.all(np.isfinite(x)):
        return "the recording has values that are not numbers"
    peak = float(np.max(np.abs(x)))
    if peak > 1.0:
        return f"the recording has a peak of {peak:.3g}, outside -1..1, so it is not real audio"
    return None


def is_unavailable(err):
    """A Gemini server that is busy or over quota (503, 429): says nothing about Jarvis, so the check is NOT TESTED, not FAIL."""
    text = f"{type(err).__name__} {err}".lower()
    return any(w in text for w in ("503", "unavailable", "overloaded", "429", "resource_exhausted", "high demand"))


def idle_seconds():
    """Seconds since the last key or mouse movement (Windows). None elsewhere."""
    if sys.platform != "win32":
        return None
    import ctypes

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(info)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info))
    return (ctypes.windll.kernel32.GetTickCount() - info.dwTime) / 1000.0


# ---------- the checks ----------
def _to_16k(audio, rate):
    audio = np.asarray(audio)
    return audio if rate == RATE else np.interp(np.arange(0, len(audio) * RATE / rate), np.arange(len(audio)) * RATE / rate, audio).astype(audio.dtype)


def synth(text):
    """Piper speaking `text`: float32 16 kHz audio, or None when no voice is installed."""
    try:
        from . import voices
        voice = voices.load_piper()
        chunks = list(voice.synthesize(text))
        audio = np.concatenate([c.audio_int16_array for c in chunks])
        return _to_16k(audio, chunks[0].sample_rate).astype(np.float32) / 32768.0
    except Exception:
        return None


def play_and_record(sd, clip, dev, tail=1.0):
    """Play `clip` (16 kHz mono float32) and record the microphone at the same moment, in ONE stream.
    WHY: sd.play() starts its own stream and cancels the sd.rec() that is running, which left an unfilled buffer (6e198)."""
    padded = np.concatenate([np.asarray(clip, dtype=np.float32), np.zeros(int(tail * RATE), dtype=np.float32)]).reshape(-1, 1)
    out_dev = sd.default.device[1]
    rec = sd.playrec(padded, samplerate=RATE, channels=1, dtype="float32", device=(dev, out_dev))
    sd.wait()
    return np.asarray(rec, dtype=np.float32).reshape(-1)


def check_mic(state, say):
    import sounddevice as sd
    from . import micpick
    name = micpick.saved_choice() or config.MIC_DEVICE or "Windows default"
    dev = micpick.device_index()
    say(f"  microphone: {name}; recording 2 s of room, then playing a tone ...")
    quiet = sd.rec(int(2 * RATE), samplerate=RATE, channels=1, dtype="float32", device=dev)
    sd.wait()
    t = np.arange(int(1.5 * RATE)) / RATE
    tone = (0.3 * np.sin(2 * np.pi * TONE_HZ * t)).astype(np.float32)
    heard = play_and_record(sd, tone, dev, tail=0.3)
    quiet = quiet.reshape(-1)
    bad = audio_problem(quiet) or audio_problem(heard)
    if bad:
        state["mic"] = False
        return Result("Microphone hears the speakers", SKIP, f"{name}: {bad}. Nothing was proved (try again, or run .\\run.ps1 -Mode mic)")
    ok, ratio = tone_heard(quiet, heard)
    state["mic"] = ok
    state["quiet"], state["heard"] = quiet, heard
    if ok:
        return Result("Microphone hears the speakers", PASS, f"{name}: the 1 kHz tone was {ratio:.0f}x louder than the room")
    return Result("Microphone hears the speakers", SKIP, f"{name}: the tone was not heard ({ratio:.1f}x). Likely: {why_not_heard(quiet, heard)}")


def check_wake(state, say):
    if not state.get("mic"):
        return Result("Wake word through the microphone", SKIP, "the microphone did not hear the test tone, so a wake test would prove nothing")
    if identity.is_custom():
        return Result("Wake word through the microphone", SKIP, "another name wakes by words: use Test in the app's Settings")
    clip = synth("Hey Jarvis.")
    if clip is None:
        return Result("Wake word through the microphone", SKIP, "no Piper voice installed to say 'hey jarvis' (run setup.ps1)")
    import sounddevice as sd
    from . import micpick
    from .wake import WAKE_BLOCK, WakeListener
    listener = WakeListener()
    dev = micpick.device_index()
    best = 0.0
    for _ in range(3):
        say("  playing 'hey jarvis' and listening ...")
        rec = play_and_record(sd, clip, dev, tail=1.0)
        bad = audio_problem(rec)
        if bad:
            return Result("Wake word through the microphone", SKIP, f"{bad}. Nothing was proved")
        pcm = np.clip(rec * 32768, -32768, 32767).astype(np.int16)
        pcm = listener._boost(pcm, True) if hasattr(listener, "_boost") else pcm
        listener.wake.reset()
        for i in range(0, len(pcm) - WAKE_BLOCK, WAKE_BLOCK):
            best = max(best, float(listener.wake.predict(pcm[i:i + WAKE_BLOCK]).get("hey_jarvis", 0.0)))
    if best >= config.WAKE_THRESHOLD:
        return Result("Wake word through the microphone", PASS, f"best score {best:.2f} (threshold {config.WAKE_THRESHOLD}) on a synthetic voice through your speakers and mic")
    return Result("Wake word through the microphone", FAIL, f"best score {best:.2f} is under the threshold {config.WAKE_THRESHOLD}; the mic heard the tone, so check the level (run .\\run.ps1 -Mode mic)")


class _FeedSource:
    """Stands in for the microphone in the Live test: sends recorded speech, in real time, then silence."""

    def __init__(self, script):
        self.script, self._stop = script, False  # script: [(start_seconds, float32 audio)]

    def start(self, on_chunk):
        import threading
        self._t = threading.Thread(target=self._run, args=(on_chunk,), daemon=True)
        self._t.start()

    def stop(self):
        self._stop = True

    def _run(self, on_chunk):
        t0, step = time.monotonic(), 2048
        total = max(s + len(a) / RATE for s, a in self.script) + 12
        while not self._stop and time.monotonic() - t0 < total:
            now = time.monotonic() - t0
            chunk = np.zeros(step, dtype=np.float32)
            for start, audio in self.script:
                i = int((now - start) * RATE)
                if 0 <= i < len(audio):
                    piece = audio[i:i + step]
                    chunk[:len(piece)] = piece
            on_chunk((np.clip(chunk, -1, 1) * 32767).astype(np.int16).tobytes())
            time.sleep(step / RATE)


class _CapturePlayer:
    def __init__(self):
        self.bytes = 0
        self.first = None

    def write(self, pcm):
        self.first = self.first or time.monotonic()
        self.bytes += len(pcm)

    def clear(self):
        pass

    def busy(self):
        return False

    def close(self):
        pass


def check_live(state, say):
    if not config.GEMINI_API_KEY:
        return [Result("Live: hears, answers, follow-up", SKIP, "no GEMINI_API_KEY in .env"),
                Result("Live: stops on voice", SKIP, "no GEMINI_API_KEY in .env")]
    q1, q2, q3 = synth("What is two plus two?"), synth("And what is that times three?"), synth("Tell me a very long story about a dragon, please.")
    if q1 is None:
        why = "no Piper voice installed to make the test speech (run setup.ps1)"
        return [Result("Live: hears, answers, follow-up", SKIP, why), Result("Live: stops on voice", SKIP, why)]
    from . import live, stopflag
    lines, results = [], []
    sess = live.LiveSession()
    players = []
    sess._player_factory = lambda: players.append(_CapturePlayer()) or players[-1]
    sess._source_factory = lambda mic, muted: _FeedSource([(0.5, q1), (16.0, q2)])
    say("  Live conversation 1 (two questions, about 40 s) ...")
    try:
        n = sess.converse(None, say=lambda *a: lines.append(" ".join(str(x) for x in a)))
    except Exception as err:
        why = f"Live did not connect: {str(err)[:120]}"
        if is_unavailable(err):  # Google busy: nothing was proved
            return [Result("Live: hears, answers, follow-up", SKIP, why + " (server busy, try again later)"), Result("Live: stops on voice", SKIP, "Live did not connect")]
        return [Result("Live: hears, answers, follow-up", FAIL, why), Result("Live: stops on voice", SKIP, "Live did not connect")]
    text = "\n".join(lines).lower()
    heard = "two" in text.split("jarvis:")[0] or "2" in text.split("jarvis:")[0]
    answered = players and players[-1].bytes > 0
    follow = n >= 2 and ("12" in text or "twelve" in text)
    if heard and answered and follow:
        results.append(Result("Live: hears, answers, follow-up", PASS, f"{n} exchanges, audio came back, follow-up '{'times three'}' answered without 'hey jarvis'"))
    else:
        results.append(Result("Live: hears, answers, follow-up", FAIL, f"heard={heard} answered={bool(answered)} exchanges={n} follow-up={follow}. Log: " + " | ".join(lines)[:300]))
    # stop
    stopflag.clear()
    players.clear()
    sess2 = live.LiveSession()
    sess2._player_factory = lambda: players.append(_CapturePlayer()) or players[-1]
    sess2._source_factory = lambda mic, muted: _FeedSource([(0.5, q3)])
    import threading

    def stopper():
        for _ in range(300):
            if players and players[-1].bytes > 0:
                time.sleep(1.0)
                stopflag.request_stop("checkall", sess2.clock())
                return
            time.sleep(0.1)
    threading.Thread(target=stopper, daemon=True).start()
    say("  Live conversation 2 (stop test, about 25 s) ...")
    try:
        sess2.converse(None, say=lambda *a: None)
    except Exception as err:
        return results + [Result("Live: stops on voice", SKIP if is_unavailable(err) else FAIL, f"conversation 2 failed: {str(err)[:100]}")]
    finally:
        stopflag.clear()
    took = sess2.stop_reactions[-1] if sess2.stop_reactions else None
    if took is None:
        results.append(Result("Live: stops on voice", SKIP, "no answer audio arrived before the stop, so nothing was stopped"))
    elif took < 0.5:
        results.append(Result("Live: stops on voice", PASS, f"audio cleared {took:.2f} s after the stop request (target 0.5 s). Esc twice and a real spoken 'stop' are NOT TESTED here"))
    else:
        results.append(Result("Live: stops on voice", FAIL, f"audio cleared {took:.2f} s after the stop request (target 0.5 s)"))
    return results


def check_subtitles(state, say):
    from . import captions, tkhost
    if not tkhost.start():
        return Result("Subtitles bar", SKIP, f"no desktop for a window here: {tkhost.error()}")
    bar = captions.CaptionBar(captions.CaptionModel(), log=lambda *_: None)
    ok = bar.start()
    bar.close()
    return Result("Subtitles bar", PASS if ok else FAIL, "the bar window opened and closed" if ok else f"the bar did not open: {bar.error}")


def check_screen(state, say):
    if not config.GEMINI_API_KEY:
        return Result("Screen reading", SKIP, "no GEMINI_API_KEY in .env")
    from . import screenread
    question = "f has domain [-4,0] and range [1,6]. g(x) = -3f(x+3)+3. What are the domain and range of g?"
    options = ["domain [-1,3], range [1,6]", "domain [-7,-3], range [-15,0]", "domain [-4,0], range [-3,3]"]
    try:
        data = screenread.solve("solve this", render_question(question, options))
    except Exception as err:
        if is_unavailable(err):
            return Result("Screen reading", SKIP, f"Gemini is busy or over quota ({str(err)[:80]}): try again later")
        return Result("Screen reading", FAIL, f"could not read the test picture: {str(err)[:120]}")
    text = screenread._norm(json.dumps(data))
    if data.get("status") == "ok" and "[-7,-3]" in text and "[-15,0]" in text:
        return Result("Screen reading", PASS, "read a rendered question with 3 options and chose domain [-7,-3], range [-15,0]")
    return Result("Screen reading", FAIL, f"status {data.get('status')}, answer {data.get('answer')!r} (correct: domain [-7,-3], range [-15,0])")


class _Tee:
    """Shows what is printed and keeps it."""

    def __init__(self, stream):
        self.stream, self.text = stream, ""

    def write(self, s):
        self.text += s
        return self.stream.write(s)

    def flush(self):
        self.stream.flush()

    def last_line(self):
        lines = [line.strip() for line in self.text.splitlines() if line.strip()]
        return lines[-1] if lines else ""


def check_pc(state, say):
    if sys.platform != "win32":
        return Result("PC control", SKIP, "needs Windows")
    from .pcbench import run as pcrun
    out = config.DATA_DIR / "pcbench-check"
    (out / "results.json").unlink(missing_ok=True)  # an old run's result must never count as this one
    say("  PC control: opening Notepad and Calculator by itself. Do not touch the mouse or keyboard (about 1 minute) ...")
    printed = _Tee(sys.stdout)
    try:
        with contextlib.redirect_stdout(printed):
            code = pcrun.main(["--runs", "1", "--only", "notepad_type,calc_add", "--stop-runs", "0", "--out", str(out)])
    except SystemExit as err:
        return Result("PC control", SKIP, f"did not start: {err}")
    except Exception as err:
        return Result("PC control", FAIL, f"could not run: {type(err).__name__}: {str(err)[:200]}")
    try:
        data = json.loads((out / "results.json").read_text(encoding="utf-8"))
        rows = data["runs"]
    except (OSError, ValueError, KeyError):
        # the benchmark prints why it gave up ("Close these first: notepad.exe"): show that, not just "no file"
        why = printed.last_line() or "it stopped without saying why"
        return Result("PC control", SKIP if code else FAIL, f"did not run: {why[:250]}")
    ok = [r for r in rows if r.get("success")]
    if rows and len(ok) == len(rows):
        return Result("PC control", PASS, f"{len(ok)}/{len(rows)} real tasks done (Notepad typing, Calculator 12+30), nothing unapproved")
    return Result("PC control", FAIL, f"{len(ok)}/{len(rows)} tasks done: " + "; ".join(str(r.get('why'))[:80] for r in rows if not r.get('success')))


CHECKS = [("mic", check_mic), ("wake", check_wake), ("live", check_live), ("subtitles", check_subtitles), ("screen", check_screen), ("pc", check_pc)]


def _stop_background(say):
    """Stop the background Jarvis (autostart), which holds the microphone and the PC helper. True when it was running and is now stopped."""
    import os
    from . import autostart, runtime
    holder = runtime.lock_holder(autostart.SUPERVISOR_LOCK)
    if holder is None:
        return False
    if holder == str(os.getppid()):  # started by the tray itself: stopping it would stop this check too
        say("  Jarvis in the background started this check, so it stays running (the microphone is shared).")
        return False
    say("  stopping Jarvis in the background for the test (it starts again afterwards) ...")
    autostart.stop_running()
    time.sleep(3)
    return True


def _restart_background(was_running, say):
    if not was_running:
        return
    import subprocess
    from .winproc import NO_WINDOW
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    say("  starting Jarvis in the background again ...")
    try:
        subprocess.Popen([str(pyw if pyw.exists() else exe), "-m", "jarvis.autostart"], cwd=str(config.ROOT),
                         creationflags=NO_WINDOW | (0x00000008 | 0x00000200 if sys.platform == "win32" else 0), stdin=subprocess.DEVNULL)
    except OSError as err:
        say(f"  could not start Jarvis again ({err}): sign out and in again, or run .\\install-autostart.ps1")


def run_all(say=print, checks=CHECKS):
    state, results = {}, []
    for key, fn in checks:
        say(f"[{key}]")
        try:
            out = fn(state, say)
        except Exception as err:  # a crash in one check must not hide the others, and is never a PASS
            out = Result(key, FAIL, f"the check itself crashed: {type(err).__name__}: {str(err)[:150]}")
        results.extend(out if isinstance(out, list) else [out])
    return results


def main(argv=None, say=print):
    identity.filter_console()
    argv = sys.argv[1:] if argv is None else argv
    if "--when-idle" in argv:
        idle = idle_seconds()
        if idle is None or idle < 300:
            say("The PC is not idle (someone used it in the last 5 minutes): not running the checks now.")
            return 0
    if "--no-wait" not in argv:
        say("Close your documents now. The checks play sounds and take over the mouse and keyboard. Starting in 10 seconds ...")
        time.sleep(10)
    stopped = _stop_background(say)
    try:
        results = run_all(say)
    finally:
        _restart_background(stopped, say)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(format_report(results), encoding="utf-8")
    for r in results:
        say(f"{r.status:11} {r.name}: {r.reason}")
    say(f"\nWritten to {OUT}")
    return 1 if any(r.status == FAIL for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
