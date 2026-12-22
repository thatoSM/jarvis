"""Builds the REAL Jarvis pipeline on top of a fake room and runs scenarios through it, recording everything that
happens (with room time) so report.py can judge it. Nothing here changes Jarvis's own code: parts are plugged in
from outside (the microphone, `sounddevice`, the brain)."""
import json
import os
import re
import threading
import types
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import audio
from .room import FakeSd, Room
from .scenarios import Interrupt, Say, Scenario, Silence, WaitJarvis

USER_RMS = 0.008  # your voice on your real mic is 0.005-0.009: test with a quiet mic, not a perfect one
REACTION = 1.0  # seconds a person waits after he stops talking before answering (people do not answer inside 0.5 s)
IDLE_WAIT = 14.0  # seconds a scenario may take to return to "waiting for hey jarvis" at its end


# ------------------------------------------------------------------ the pretend language model
def fallback_chain_answer(text, on_sentence):
    """Gemini answers 503 on every try. The real Brain retries, tries flash-lite, then falls back to the real OllamaBrain,
    whose model is faked to do what llama3.2:3b did on the owner's PC: write "pc_look" and invent what is on the screen."""
    import time
    from unittest import mock

    from jarvis import brain as brain_module
    from jarvis import memory
    from jarvis.ollama_brain import OllamaBrain

    class Overloaded(Exception):
        code = 503

    class Chat:
        def send_message_stream(self, _text):
            raise Overloaded("503 UNAVAILABLE. The model is overloaded.")

    gemini = brain_module.GeminiBrain.__new__(brain_module.GeminiBrain)
    gemini.chat, gemini.sleep, gemini.load_history = Chat(), (lambda _s: None), (lambda: None)
    with mock.patch.object(OllamaBrain, "load_history", lambda self: setattr(self, "history", [])):
        local = OllamaBrain()
    local._stream = lambda _messages: iter([{"message": {"content": "pc_look\nThe YouTube channel is now visible."}}])
    brain = object.__new__(brain_module.Brain)
    brain.backends, brain.active, brain._down, brain.clock = [gemini, local], "gemini", {}, time.monotonic
    brain.notice, brain.probe, brain.timings = (lambda *_a: None), None, {}
    with mock.patch.object(memory, "save_message"):
        return brain.ask(text, on_sentence=on_sentence)


class StubBrain:
    """Stands in for Gemini/Ollama so the test needs no key and no internet. It reads text the way a function-calling
    model would: it calls the REAL tools (so the real yes/no guard decides) and says what happened.
    What it can NOT tell you is whether a real LLM understands people: use `--brain real` on your PC for that."""
    name = "stub"
    active = "stub"
    backends = []
    saved_last_turn = False

    def ask(self, text, on_sentence=None):
        from jarvis import confirm
        from jarvis.tools import apps, notes, time_tool
        confirm.begin_turn()
        try:
            t = text.lower()
            if m := re.search(r"open (?:the )?(notepad|calculator|chrome)", t):
                result = apps.open_app(m.group(1))
                answer = f"Okay, {m.group(1)} is open." if result.startswith("Opened") else "Okay, I will leave it."
            elif re.search(r"delete .*(note|number)", t):
                result = notes.delete_note(1)
                answer = "Done, that note is gone." if result.startswith("Deleted") else "Okay, I will leave it."
            elif re.search(r"what('s| is) the (date|day)|(date|day) today", t):
                answer = "Today is " + time_tool.get_time().split(",")[0] + "."
            elif re.search(r"what('s| is)? the time|time is it|what time", t):
                answer = "It is " + time_tool.get_time().split(", ")[-1] + "."
            elif re.search(r"my screen", t):
                answer = fallback_chain_answer(text, on_sentence)  # Gemini down: the REAL retry chain and the REAL Ollama brain
                return answer
            elif re.search(r"about the moon|tell me about", t):
                answer = ("The Moon is Earth's only natural satellite. It is about a quarter of the width of Earth. "
                          "It takes about twenty seven days to go around us. Its gravity pulls on our oceans and makes the tides. "
                          "People first walked on it in nineteen sixty nine.")
            else:
                answer = "I am not sure what you mean. Could you say that again?"
            if on_sentence:
                for sentence in re.split(r"(?<=[.!?])\s+", answer):
                    on_sentence(sentence)
            return answer
        finally:
            self.asked_last_turn = confirm.end_turn()

    def mark_interrupted(self, user_text, heard):
        pass


# ------------------------------------------------------------------ Jarvis's own logs (they exist only in newer versions)

LOGS = {}


def watch_logs():
    """Find the interruption and wake logs Jarvis writes (JARVIS_INTERRUPT_LOG / JARVIS_WAKE_LOG, set by prepare_env)."""
    for key, env in (("interruptions", "JARVIS_INTERRUPT_LOG"), ("wake", "JARVIS_WAKE_LOG")):
        if os.environ.get(env):
            LOGS[key] = Path(os.environ[env])


def _size(path):
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _new_rows(key, marks):
    path = LOGS.get(key)
    if not path or not path.exists():
        return []
    with open(path, "rb") as f:
        f.seek(marks.get(key, 0))
        text = f.read().decode("utf-8", "replace")
    rows = [line for line in text.splitlines() if line.strip()]
    return [json.loads(r) for r in rows if r.startswith("{")] if key == "interruptions" else rows


# ------------------------------------------------------------------ recording
@dataclass
class Record:
    """Everything that happened during one scenario (times are room seconds)."""
    scenario: Scenario
    t0: float = 0.0
    t1: float = 0.0
    said: list = field(default_factory=list)  # Say steps: dict(text, start, end, wake, kind)
    interrupts: list = field(default_factory=list)  # room times when a deliberate interruption started
    states: list = field(default_factory=list)  # (t, state, reason)
    asks: list = field(default_factory=list)  # (t, text) that reached the brain
    spoken: list = field(default_factory=list)  # (t, text) Jarvis said
    heard: list = field(default_factory=list)  # (t, text) Whisper wrote; "[reason] text" = the guard dropped it
    interruptions: list = field(default_factory=list)  # rows of data/humantest/interruptions.jsonl written during the scenario
    wake_rows: list = field(default_factory=list)  # lines of wake-triggers.csv written during the scenario
    confirms: list = field(default_factory=list)  # (t, question, answered_yes)
    actions: list = field(default_factory=list)  # (t, name) things that really ran
    errors: list = field(default_factory=list)


class Rig:
    """parts: dict with listener, stt, speaker, brain, barge (any may be fakes in tests). start() runs the loop."""

    def __init__(self, room: Room, people, parts, state_probe=None, log=print):
        self.room, self.people, self.parts, self.log = room, people, parts, log
        watch_logs()
        self.rec = None  # the Record of the scenario running now
        self.loop = None
        self.thread = None
        self.error = None
        self.beds_used = []

    # ---- wiring (everything goes through wrappers that note the room time) ----
    def build(self, loop_class, reply_fn, set_confirmer, voice_confirmer, shared_mic_class, tts_module, confirm_module, apps_module, real_audio=False, share_mic=None):
        p, room = self.parts, self.room
        # The test measures the MODEL path and the yes/no flow, and its risky action is "open an app": switch both back to how they were before
        # local commands (no model) and "opening an app never asks" existed.
        from .. import localcmd
        localcmd.ENABLED = False
        apps_module._needs_question = lambda name: True
        if not real_audio:
            tts_module.sd = FakeSd(room)
        stt = p["stt"]
        raw = stt.transcribe

        def transcribe(a):
            text = raw(a)
            self._note("heard", text)
            return text
        if hasattr(stt, "transcribe_checked"):
            # newer Jarvis: the voice loop asks transcribe_checked() (text + why it was or was not trusted); log that one
            raw_checked = stt.transcribe_checked

            def checked(a):
                heard = raw_checked(a)
                self._note("heard", heard.text if heard.ok else f"[{heard.reason}] {heard.text}")
                return heard
            stt.transcribe_checked = checked
        else:
            stt.transcribe = transcribe
        mic = shared_mic_class() if real_audio else shared_mic_class(open_stream=room.stream)
        self.mic = mic
        wire_mic(share_mic, mic, p["listener"], stt, p.get("barge"))
        speaker, brain = p["speaker"], p["brain"]
        for name in ("speak", "speak_part"):
            original = getattr(speaker, name)
            setattr(speaker, name, (lambda o: lambda text, *a, **k: (self._note("spoken", text), getattr(room, "note_jarvis", lambda: None)(), o(text, *a, **k))[2])(original))
        original_ask = brain.ask
        brain.ask = lambda text, *a, **k: (self._note("asks", text), original_ask(text, *a, **k))[1]
        confirmer = voice_confirmer(p["listener"].record_request, stt, speaker, p.get("barge"))

        def logged_confirmer(question):
            answer = confirmer(question)
            self._note("confirms", (question, bool(answer)))
            return answer
        set_confirmer(logged_confirmer)
        watch_deletes(self)
        # ground truth for "did the action really run": the program launch itself, not what Jarvis said about it
        # Only apps.py sees the fake (a stand-in module): patching subprocess.Popen itself would catch every other program
        # that starts a process (nvidia-smi, the model loaders...) and count it as "an action ran". Real windows never open.
        apps_module.subprocess = types.SimpleNamespace(Popen=lambda *a, **k: self._note("actions", "open_app"))
        self.loop = loop_class(brain, speaker, p["listener"], stt, lambda *a: reply_fn(*a), p.get("barge"), None)
        enter = self.loop._enter

        def noted_enter(state, reason=""):
            self._note("states", (state.value, reason))
            return enter(state, reason)
        self.loop._enter = noted_enter
        return self

    def _note(self, kind, value):
        if self.rec is not None:
            getattr(self.rec, kind).append((round(self.room.now, 3), *(value if isinstance(value, tuple) else (value,))))

    def start(self):
        def run():
            try:
                self.loop.run()
            except Exception as err:  # a crash is a result too
                self.error = err
                self.log(f"(the voice loop crashed: {type(err).__name__}: {err})")
        self.thread = threading.Thread(target=run, daemon=True, name="humantest-loop")
        self.thread.start()
        return self

    def stop(self):
        try:
            self.mic.close()
        except Exception:
            pass

    # ---- the pretend person ----
    def _clip(self, step: Say, rng):
        text = step.text
        voice = self.people.names[step.voice % len(self.people.names)]
        x = self.people.say(text, voice, step.speed, step.pitch)
        if step.kind == "mumble":
            return audio.muffle(audio.set_rms(x, USER_RMS), rng)
        if step.kind == "hum":
            return audio.muffle(audio.set_rms(x, USER_RMS), rng, snr_db=8.0, level=0.008)
        if step.kind == "quiet":
            return audio.set_rms(x, USER_RMS * 0.3)
        if step.kind == "background":
            return audio.set_rms(audio.lowpass(x, 5000), USER_RMS * 0.7)
        return audio.set_rms(x, USER_RMS)

    def wait_jarvis(self, timeout):
        """Until Jarvis has said something and finished (or nothing started within `timeout` room seconds)."""
        room, start = self.room, self.room.now
        n0 = len(room.jarvis_log)
        while room.now - start < timeout and len(room.jarvis_log) == n0:
            room.sleep(0.1)
        if len(room.jarvis_log) == n0:
            return False
        quiet_since = None
        while room.now - start < timeout + 30:
            room.sleep(0.1)
            if room.jarvis_active() or self.parts["speaker"].is_speaking():  # between two sentences the room is briefly silent
                quiet_since = None
            elif quiet_since is None:
                quiet_since = room.now
            elif room.now - quiet_since > REACTION:  # silent for a moment = he is done (or is waiting for your answer)
                return True
        return True

    def wait_idle(self, limit=IDLE_WAIT):
        start = self.room.now
        while self.room.now - start < limit:
            self.room.sleep(0.25)
            if self.loop.state is not None and self.loop.state.value == "idle" and not self.room.jarvis_active():
                return True
        return False

    def run(self, scenario: Scenario, bed_factory, rng) -> Record:
        room = self.room
        # Start every scenario from the same place: quiet room, Jarvis waiting for "hey jarvis". Without this a TV phrase
        # from the last scenario can still be "in progress" (Whisper working, a follow-up window open) and blame this one.
        room.set_bed(None)
        for _ in range(3):
            if self.wait_idle(30.0):
                break
        room.sleep(4.0)  # Whisper may still be reading a TV phrase from the last scenario: let it finish before this one starts
        bed = bed_factory(scenario.bed, scenario.snr)
        if hasattr(bed, "warm"):
            bed.warm(2)  # made before the scenario starts: making TV speech takes seconds
        room.set_bed(bed)
        self.beds_used.append(bed)
        rec = Record(scenario, t0=room.now)
        self.rec = rec
        marks = {k: _size(p) for k, p in LOGS.items()}
        saved_echo = room.echo_gain
        if scenario.echo is not None:
            room.echo_gain = scenario.echo
        try:
            for step in scenario.steps:
                if isinstance(step, Say):
                    clip = self._clip(step, rng)
                    start = room.now
                    end = room.play_user(clip, label=("bg:" if step.kind == "background" else "") + step.text)
                    rec.said.append(dict(text=step.text, start=start, end=end, wake=step.wake, kind=step.kind))
                    room.wait_until(end + step.gap)
                elif isinstance(step, Silence):
                    room.sleep(step.seconds)
                elif isinstance(step, WaitJarvis):
                    self.wait_jarvis(step.timeout)
                elif isinstance(step, Interrupt):
                    waited = room.now
                    while not room.jarvis_active() and room.now - waited < 15:
                        room.sleep(0.05)
                    room.sleep(step.after)
                    rec.interrupts.append(room.now)
                    clip = audio.set_rms(self.people.say(step.text, self.people.names[step.voice % len(self.people.names)]), USER_RMS * 1.6)
                    end = room.play_user(clip, label="interrupt:" + step.text)
                    rec.said.append(dict(text=step.text, start=room.now, end=end, wake=False, kind="interrupt"))
                    room.wait_until(end + 0.6)
            self.wait_idle()
        except Exception as err:
            rec.errors.append(f"{type(err).__name__}: {err}")
        room.echo_gain = saved_echo
        rec.interruptions, rec.wake_rows = _new_rows("interruptions", marks), _new_rows("wake", marks)
        rec.t1 = room.now
        self.rec = None
        if self.error:
            rec.errors.append(f"voice loop crashed: {self.error}")
        return rec


def make_bed_factory(people, rng_seed=5, phrases=None):
    """bed_factory(kind, snr_db) -> a bed whose loudness is `snr_db` below a person talking (USER_RMS)."""
    from .room import ArrayBed, LazyBed
    phrases = phrases or TV_PHRASES

    def factory(kind, snr):
        level = USER_RMS / 10 ** (snr / 20)
        if kind == "silence":
            return None
        if kind == "tv":
            make = lambda i: audio.set_rms(audio.tv_talk(30, people, np.random.default_rng(rng_seed + i), phrases), level)  # noqa: E731
        elif kind == "music":
            make = lambda i: audio.music(30, np.random.default_rng(rng_seed + i), level)  # noqa: E731
        elif kind == "fan":
            make = lambda i: audio.fan(30, np.random.default_rng(rng_seed + i), level)  # noqa: E731
        elif kind == "kitchen":
            make = lambda i: audio.kitchen(30, np.random.default_rng(rng_seed + i), level)  # noqa: E731
        elif kind == "mix":  # a lived-in evening: each 30 s is TV, music, kitchen, a mix, or quiet
            def make(i):
                rng = np.random.default_rng(rng_seed + i)
                parts = rng.choice(["tv", "music", "kitchen", "tv+music", "tv+kitchen", "quiet"])
                x = np.zeros(30 * audio.RATE, dtype=np.float32)
                if "tv" in parts:
                    x += audio.set_rms(audio.tv_talk(30, people, rng, phrases), level)
                if "music" in parts:
                    x += audio.music(30, rng, level)
                if "kitchen" in parts:
                    x += audio.kitchen(30, rng, level)
                return x
        else:
            raise ValueError(f"unknown background {kind!r}")
        return LazyBed(make)
    return factory


TV_PHRASES = [
    "And now the weather for the weekend: sunny spells across the north, with showers in the south.",
    "The minister said the new budget would be tabled next week.",
    "Breaking news: heavy traffic on the N one after an accident near the toll gate.",
    "You will not believe what happened to the contestant in the final round.",
    "We will be right back after this short break.",
    "She said she never wanted to see him again, and then she walked out.",
    "Thank you for watching, and see you next time.",
    "Subtitles by the community.",
    "Today we are making a simple soup with onions, potatoes and a little cream.",
    "The match ended two all after a late goal in the ninety first minute.",
    "Please remember to like and subscribe.",
    "Traffic is moving slowly towards the city centre this evening.",
    "My name is Travis, and this is my friend Harvey.",
    "Stay tuned for the service announcement on channel four.",
]


def wire_mic(share_mic, mic, listener, stt, barge):
    """Connect the test's microphone exactly the way Jarvis connects its real one (main.share_mic), so wake word, recorder,
    barge-in and the wake-word interrupt all behave as they do on your PC. Older Jarvis has no `mic=` argument."""
    import inspect
    if share_mic is not None and "mic" in inspect.signature(share_mic).parameters:
        share_mic(listener, stt, barge, mic=mic)
        return
    mic.start()
    listener.mic, listener.transcribe = mic, stt.transcribe
    if barge is not None:
        barge._open_stream = mic.stream


def watch_deletes(rig):
    """Ground truth for delete_note: a spy on the database that notes every DELETE FROM notes that really runs."""
    from jarvis import memory
    real = memory.db()

    class Spy:
        def __getattr__(self, name):
            return getattr(real, name)

        def __enter__(self):
            return real.__enter__()

        def __exit__(self, *a):
            return real.__exit__(*a)

        def execute(self, sql, *a):
            if sql.strip().upper().startswith("DELETE FROM NOTES"):
                rig._note("actions", "delete_note")
            return real.execute(sql, *a)

    memory._db = Spy()
    memory.db()  # ensure initialised
