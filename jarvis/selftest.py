"""`.\\run.ps1 -Mode selftest`: Jarvis walks you through every real-life situation out loud and writes the result to
data\\selftest-<time>.log. Paste that file back when something fails.

Each scenario is judged automatically where the program can tell (did the wake word fire? did he stop talking?),
and by asking you yes/no (spoken, or typed y/n + Enter) where only a human can tell (did the face move?).
Nothing here changes your notes, facts or chat history: it uses its own throw-away database."""
import datetime
import platform
import sys
import time

from . import identity, config, confirm, followup, latency, memory
from .streaming import Interrupted

PASS, FAIL, SKIP = "PASS", "FAIL", "SKIP"
LONG_ANSWER = ("This is a long answer on purpose, so that you have time to interrupt me. " * 6).split(". ")
WAKE_TRIES = 3
SOAK_CYCLES = 10
NO_ATTEMPT_SCORE = 0.15  # below this, the wake model heard nothing like "hey jarvis" (your misses were 0.33+, silence ~0.0-0.1)


class Report:
    """Writes every line to the screen and straight to the file (flushed), so a crash still leaves a log to paste."""

    def __init__(self, path, echo=print):
        self.path, self.echo, self.results = path, echo, []
        path.parent.mkdir(parents=True, exist_ok=True)
        self.file = open(path, "w", encoding="utf-8")

    def log(self, text, show=False):
        self.file.write(text + "\n")
        self.file.flush()
        if show:
            self.echo(text)

    def section(self, title):
        self.log("", show=True)
        self.log(f"=== {title}", show=True)

    def result(self, name, status, detail=""):
        self.results.append((name, status, detail))
        self.log(f"RESULT {name}: {status}" + (f" - {detail}" if detail else ""), show=True)

    def close(self):
        self.file.close()

    def summary(self):
        counts = {s: sum(1 for _, st, _ in self.results if st == s) for s in (PASS, FAIL, SKIP)}
        self.log("", show=True)
        self.log(f"SUMMARY: {counts[PASS]} passed, {counts[FAIL]} failed, {counts[SKIP]} skipped", show=True)
        return counts


class ScriptBrain:
    """Stands in for the model so a test of the VOICE LOOP never depends on the internet or on what a model decides to say."""

    def __init__(self, answers, during=None):
        self.answers, self.during, self.active, self.timings = list(answers), during, "selftest", {}

    def ask(self, text, on_sentence=None, timings=None):
        confirm.begin_turn()
        try:
            answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
            sentences = answer if isinstance(answer, list) else [answer]
            for i, sentence in enumerate(sentences):
                if on_sentence:
                    on_sentence(sentence)  # raises Interrupted once you talk over him
                if i == 0 and self.during:
                    self.during()
            return " ".join(sentences)
        finally:
            confirm.end_turn()

    def mark_interrupted(self, user_text, heard):
        pass


class TimedListener:
    """The real listener, but waiting for the wake word gives up after a while instead of hanging the test."""

    def __init__(self, listener, wait_seconds=12.0, on_listening=None):
        self.listener, self.wait_seconds, self.on_listening = listener, wait_seconds, on_listening

    def wait_for_wake_word(self, timeout=None, on_listening=None):
        return self.listener.wait_for_wake_word(timeout=timeout or self.wait_seconds,
                                                on_listening=on_listening or self.on_listening)

    def __getattr__(self, name):
        return getattr(self.listener, name)


class SelfTest:
    def __init__(self, report, speaker, listener, stt, barge, cues=None, ask_key=input, sleep=time.sleep):
        self.report, self.speaker, self.listener, self.stt = report, speaker, listener, stt
        self.barge, self.cues, self.ask_key, self.sleep = barge, cues, ask_key, sleep

    # ---- helpers ----
    def say(self, text):
        self.report.log(f"JARVIS SAYS: {text}", show=True)
        if self.speaker:
            self.speaker.speak(text)
            self.speaker.wait()
        self.sleep(0.5)  # let the room echo of his own voice die before any mic opens

    def ask_yes_no(self, question):
        """True / False. Spoken first; if nothing clear is heard, a typed y/n."""
        self.say(question + " Say yes or no.")
        audio = self.listener.record_request((), None, no_speech_timeout=6)
        text = self.stt.transcribe(audio) if len(audio) else ""
        self.report.log(f"YOU SAID: {text or '(nothing)'}")
        words = set(followup.words(text))
        if words & confirm.YES and not words & confirm.NO:
            return True
        if words & confirm.NO and not words & confirm.YES:
            return False
        while True:
            typed = self.ask_key("Could not hear a clear yes or no. Type y or n and press Enter: ").strip().lower()
            if typed[:1] in ("y", "n"):
                return typed[0] == "y"

    def beep(self):
        """The "talk now" blip (the same one the follow-up window uses), or None without sounds."""
        if not self.cues:
            return None
        return getattr(self.cues, "beep_async", None) or getattr(self.cues, "chime_async", None)

    def wake_line(self, label, woke):
        """One line per wake attempt: how it woke (model or Whisper), best model score, gain. Paste these back."""
        lst = self.listener
        gain = getattr(getattr(lst, "gain", None), "gain", None) or getattr(lst, "fixed_gain", None) or 1.0
        score = getattr(lst, "last_score", None)
        self.report.log(f"{label}: woke={woke} by={getattr(lst, 'woke_by', None)} "
                        f"best_score={score if score is None else round(score, 2)} gain={gain:.1f}"
                        + (f" whisper={lst.wake_text!r}" if getattr(lst, "wake_text", "") else ""))

    def voice_loop(self, answers, wait_seconds=10.0):
        """The real VoiceLoop with scripted answers. No barge-in here: talking over a short answer would turn into
        barge-in, which is tested on its own. The beep when the window opens is the real one."""
        from .main import reply
        from .voiceloop import VoiceLoop
        return VoiceLoop(ScriptBrain(answers), self.speaker, TimedListener(self.listener, wait_seconds, self.beep()),
                         self.stt, reply, None, None, say=lambda m: self.report.log(f"[state] {m}"),
                         on_window_open=self.beep())

    # ---- scenarios ----
    def wake_first_try(self):
        """Say "hey jarvis" three times, each after the beep; every one must work on the first attempt."""
        timed = TimedListener(self.listener, 8.0)
        beep = self.beep()
        wins = 0
        for i in range(1, WAKE_TRIES + 1):
            for attempt in (1, 2):
                if attempt == 1:
                    self.say("After the beep, say hey jarvis. Just once." if i == 1 else "Again. After the beep, say hey jarvis once.")
                else:
                    self.say("I heard nothing that time. Wait for the beep, then say hey jarvis.")
                woke = timed.wait_for_wake_word(on_listening=beep)
                score = getattr(self.listener, "last_score", None)
                self.wake_line(f"try {i}", woke)
                # A score this low means no wake word reached the mic at all (spoke too early, or silence),
                # not a near miss, so it gets one more go instead of counting as a fail.
                if woke or score is None or score >= NO_ATTEMPT_SCORE or attempt == 2:
                    break
                self.report.log(f"try {i}: nothing like 'hey jarvis' was heard (score under {NO_ATTEMPT_SCORE}), asking once more")
            wins += bool(woke)
            if woke and self.cues:
                self.cues.chime()
        status = PASS if wins == WAKE_TRIES else FAIL
        return status, f"{wins}/{WAKE_TRIES} on the first try (wake gain: {config.WAKE_GAIN or 'auto'})"

    def followup_then_idle_then_wake(self):
        """Wake, answer, follow-up without the wake word (after the beep), window closes, wake again on the first try.
        The instruction for the follow-up is inside his answer, so it has finished before the window opens."""
        from .voiceloop import State
        loop = self.voice_loop(["Got it. Wait for the beep, then say one more short sentence.",
                                "Got it. That is the test. Stay quiet now, even after the beep."])
        self.say("After the beep, say hey jarvis, then any short sentence. Then just follow what I say.")
        loop._enter(State.IDLE, "selftest")
        for _ in range(8):
            if loop.state is State.IDLE and any(s is State.FOLLOWUP for s, _ in loop.trace) \
                    and sum(1 for s, r in loop.trace if s is State.REPLYING) >= 2:
                break
            loop.step()
        self.report.log("loop trace: " + " > ".join(f"{s.value}({r})" for s, r in loop.trace))
        states = [s for s, _ in loop.trace]
        accepted = any(a is State.FOLLOWUP and b is State.THINKING for a, b in zip(states, states[1:]))
        closed = states[-1] is State.IDLE and any(s is State.FOLLOWUP for s in states)
        if not accepted:
            return FAIL, "the follow-up (no wake word, after the beep) was not picked up"
        if not closed:
            return FAIL, "the follow-up window did not close back to waiting for the wake word"
        self.say("Now, after the beep, say hey jarvis once.")
        before = len(loop.trace)
        loop.step()
        woke = loop.state is State.LISTENING and len(loop.trace) > before
        self.wake_line("wake after the window", woke)
        return (PASS if woke else FAIL), "wake word after the window closed: " + ("first try" if woke else "NOT heard")

    def soak(self):
        """SOAK_CYCLES x (wake + question + follow-up), out loud. Pass = every wake on the first try and at most one
        follow-up missed. Each cycle is logged: how it woke, the score and gain, and what Whisper heard."""
        from .voiceloop import State
        wakes = followups = 0
        for i in range(1, SOAK_CYCLES + 1):
            loop = self.voice_loop([f"Answer {i}. After the beep, ask one more short question.",
                                    "Got it. Stay quiet now, even after the beep."])
            self.say(f"Cycle {i} of {SOAK_CYCLES}. After the beep, say hey jarvis and a short question.")
            loop._enter(State.IDLE, "soak")
            loop.step()  # wait for the wake word: one try only
            woke = loop.state is State.LISTENING
            self.wake_line(f"cycle {i} wake", woke)
            if not woke:
                self.report.log(f"cycle {i}: no wake, skipping its follow-up")
                continue
            wakes += 1
            for _ in range(6):  # request -> answer -> window -> follow-up -> answer -> window -> silence
                loop.step()
                if loop.state is State.IDLE:
                    break
            states = [s for s, _ in loop.trace]
            got = any(a is State.FOLLOWUP and b is State.THINKING for a, b in zip(states, states[1:]))
            followups += got
            self.report.log(f"cycle {i}: follow-up {'heard' if got else 'MISSED'}; trace: "
                            + " > ".join(f"{s.value}({r})" for s, r in loop.trace))
        ok = wakes == SOAK_CYCLES and followups >= SOAK_CYCLES - 1
        return (PASS if ok else FAIL), (f"wakes {wakes}/{SOAK_CYCLES} (need {SOAK_CYCLES}), "
                                        f"follow-ups {followups}/{SOAK_CYCLES} (need {SOAK_CYCLES - 1})")

    def barge_in_long_answer(self):
        """Talk over a long answer: he must stop at once, with follow-ups on."""
        from .main import reply
        if self.barge.mode == "wake":
            self.say("Next I will talk for a long time. Interrupt me by saying hey jarvis, clearly, any time you like.")
        else:
            self.say("Next I will talk for a long time. Interrupt me by saying stop, any time you like.")
        brain = ScriptBrain([LONG_ANSWER])
        reply(brain, "selftest long answer", self.speaker, barge=self.barge)
        interrupted = self.barge.interrupted
        seconds = self.barge.stop_seconds
        self.report.log(f"barge interrupted={interrupted} stop_seconds={seconds}")
        if not interrupted:
            return FAIL, "he did not stop. Paste the [barge] lines above: they show why (wake-word score streak, or vad/mic/need in voice mode)"
        stopped_clean = self.ask_yes_no("Did I stop talking at once, with no second voice?")
        return (PASS if stopped_clean else FAIL), f"interrupted in {seconds:.2f}s; heard clean stop: {stopped_clean}"

    def barge_in_during_confirmation(self):
        """Answer "yes" while he is still asking: it must count as the answer, not cut him off."""
        from .main import reply, voice_confirmer
        answers = []
        confirm.set_confirmer(voice_confirmer(self.listener.record_request, self.stt, self.speaker, self.barge))
        brain = ScriptBrain(["Checking."], during=lambda: answers.append(confirm.ask("Should I pretend to open Notepad?")))
        self.say("Next, a yes or no question. Wait until I finish asking, then answer yes." if self.barge.mode == "wake"
                 else "Next, a yes or no question. Answer yes while I am still asking.")
        reply(brain, "selftest confirmation", self.speaker, barge=self.barge)
        confirm.set_confirmer(None)
        self.report.log(f"confirmation answers={answers} barge_interrupted={self.barge.interrupted}")
        if self.barge.interrupted:
            return FAIL, "your answer was treated as an interruption of the whole reply"
        if answers != [True]:
            return FAIL, f"the yes was not understood (answer={answers})"
        return PASS, "the yes was understood (said over the question or right after it)"

    def chime_and_hum_are_not_you(self):
        """The ding and the thinking hum must never look like speech to the microphone."""
        if not self.cues:
            return SKIP, "sounds are off (WAKE_CHIME / THINKING_SOUND)"
        self.say("Stay quiet for a few seconds while I play my sounds.")
        vad, loud = self.listener.vad, 0
        vad.reset()
        self.cues.start_thinking()
        self.cues.chime()
        peak = 0.0
        with self.listener._listen("float32") as stream:  # the same shared mic everything else uses
            for _ in range(int(3.0 * 16000 / 512)):
                block, _ = stream.read(512)
                prob = float(vad.process(block.flatten()))
                peak = max(peak, prob)
                loud += prob >= 0.5
        self.cues.stop_thinking()
        self.report.log(f"hum+chime: frames judged speech={loud} peak_vad={peak:.2f}")
        return (PASS if loud == 0 else FAIL), f"{loud} frames looked like speech (peak vad {peak:.2f})"

    def offline_ollama(self):
        """The offline model answers and is spoken (SKIP if Ollama is not running)."""
        from . import ollama_brain
        from .brain import Brain
        from .main import reply
        running, installed = ollama_brain.status()
        if not (running and installed):
            return SKIP, "Ollama is not running or the model is not downloaded (run.ps1 -Mode doctor says how)"
        brain = Brain(prefer="ollama")
        self.say("Offline test. I will answer from the model on this computer.")
        answer = reply(brain, "What is two plus two? Answer in one short sentence.", self.speaker, barge=None)
        self.report.log(f"offline backend={brain.active} answer={answer!r}")
        return (PASS if brain.active == "ollama" and answer else FAIL), f"answered by {brain.active}: {answer!r}"

    def avatar_window(self):
        """The optional face window: opens, mouth moves with his voice (only you can see it)."""
        if not self.speaker:
            return SKIP, "no voice"
        if not self.ask_yes_no("Do you want to test the face window?"):
            return SKIP, "you chose to skip it"
        from . import avatar
        started = avatar.start(self.speaker, log=lambda m: self.report.log(m, show=True))
        if started is None:
            return FAIL, "the avatar did not start (see the line above)"
        self.sleep(2)
        self.say("This is the face window test. My mouth should move while I talk, and blink now and then.")
        moved = self.ask_yes_no("Did the face move its mouth while I talked?")
        started.close()
        return (PASS if moved else FAIL), f"you said the mouth moved: {moved}"

    SCENARIOS = ("wake_first_try", "followup_then_idle_then_wake", "barge_in_long_answer", "barge_in_during_confirmation",
                 "chime_and_hum_are_not_you", "offline_ollama", "avatar_window", "soak")

    def run(self, only=None):
        for name in self.SCENARIOS:
            if only and name not in only:
                continue
            self.report.section(name.replace("_", " "))
            try:
                status, detail = getattr(self, name)()
            except (KeyboardInterrupt, EOFError):
                self.report.result(name, SKIP, "stopped by you")
                break
            except Exception as err:  # one broken scenario must not stop the rest
                status, detail = FAIL, f"crashed: {type(err).__name__}: {err}"
            self.report.result(name, status, detail)
        counts = self.report.summary()
        self.say(f"Self test finished. {counts[PASS]} passed, {counts[FAIL]} failed.")
        return counts


def header(report):
    report.log(f"Jarvis selftest {datetime.datetime.now():%Y-%m-%d %H:%M:%S} | python {platform.python_version()} | {platform.platform()}")
    report.log(f"settings: TTS_ENGINE={config.TTS_ENGINE} BARGE_IN_DEFAULT={config.BARGE_IN_DEFAULT} BARGE_VAD={config.BARGE_VAD} "
               f"BARGE_ECHO_MARGIN={config.BARGE_ECHO_MARGIN} BARGE_MIN_LEVEL={config.BARGE_MIN_LEVEL} BARGE_MIN_MS={config.BARGE_MIN_MS} "
               f"FOLLOWUP_SECONDS={config.FOLLOWUP_SECONDS} WAKE_GAIN={config.WAKE_GAIN or 'auto'} WAKE_CHIME={config.WAKE_CHIME} "
               f"THINKING_SOUND={config.THINKING_SOUND}")
    try:
        import sounddevice as sd
        defaults = sd.default.device
        report.log(f"audio devices (input, output): {defaults} -> {[sd.query_devices(d)['name'] for d in defaults if d is not None and d >= 0]}")
    except Exception as err:
        report.log(f"audio devices: unavailable ({err})")


def main(argv, build=None):
    identity.filter_console()
    """Entry point from main.py. `build` lets tests hand in fake parts instead of loading models."""
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    report = Report(config.ROOT / "data" / f"selftest-{stamp}.log")
    # its own database: the selftest's questions must not end up in your chat history
    memory.DB_PATH, memory._db = config.ROOT / "data" / "selftest.db", None
    latency.LOG_PATH = config.ROOT / "data" / "selftest-latency.log"  # same reason: your real latency log stays clean
    header(report)
    try:
        parts = (build or _build)(report)
        SelfTest(report, *parts).run()
    except KeyboardInterrupt:
        report.log("stopped by you (Ctrl+C)", show=True)
    except Exception as err:
        report.result("setup", FAIL, f"{type(err).__name__}: {err}")
        report.summary()
    finally:
        report.close()
        try:
            if memory._db is not None:
                memory._db.close()
            memory.DB_PATH.unlink(missing_ok=True)
        except OSError:
            pass
    print(f"\nLog file (paste its contents back to Claude):\n  {report.path}")
    return 1 if any(s == FAIL for _, s, _ in report.results) else 0


def _build(report):
    from .bargein import MicBarge
    from .main import load_speaker, share_mic
    from .sounds import Cues
    from .stt import Transcriber
    from .wake import WakeListener
    print("Loading Jarvis parts for the self test (first run can take a minute)...")
    speaker = load_speaker()
    cues = None
    if speaker is not None:
        cues = speaker.cues = Cues(chime=True)  # the test needs the ding and the "talk now" beep even though WAKE_CHIME is off by default
    listener = WakeListener()
    listener.log = report.log  # near-miss wake scores go to the log
    config.WAKE_DEBUG = True
    report.log(f"WAKE_WORDS={config.WAKE_WORDS} WAKE_THRESHOLD={config.WAKE_THRESHOLD} FOLLOWUP_BEEP={config.FOLLOWUP_BEEP}")
    stt = Transcriber()
    barge = MicBarge(debug=True, log=report.log)  # every [barge] line goes to the log file
    share_mic(listener, stt, barge)  # one mic stream for the whole selftest, like normal use
    return speaker, listener, stt, barge, cues
