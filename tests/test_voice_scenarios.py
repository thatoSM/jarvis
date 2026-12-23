"""Whole-loop scenarios with mocked audio: no mic, speakers, GPU or network.
A fake "room" feeds the REAL barge-in watcher frames taken from the user's real PC log (tests/barge_log_fixture.txt:
his echo, then you talking over him); the REAL Speaker, reply(), VoiceLoop, Cues and Brain router run on top of it.
(Named to sort after test_commands, which swaps in a fake Gemini library before jarvis.brain loads.)

What this proves: the logic and the thread timing. What it cannot prove: how your real mic, speakers and room
behave. That is what `.\\run.ps1 -Mode selftest` is for."""
import contextlib
import io
import os
import pathlib
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

import numpy as np

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "scenarios.db")
os.environ["GEMINI_API_KEY"] = "fake-key"
for name in ("sounddevice", "piper_tts"):
    try:
        __import__(name)
    except Exception:
        sys.modules[name] = types.ModuleType(name)
sys.modules["sounddevice"].__dict__.setdefault("play", None)
sys.modules["piper_tts"].__dict__.setdefault("PiperVoice", object)

from jarvis import avatar, bargein, brain as brain_module, config, confirm, followup, health, latency, main, sounds, tts  # noqa: E402
from jarvis.streaming import Interrupted  # noqa: E402
from jarvis.voiceloop import State, VoiceLoop  # noqa: E402

FIXTURE = pathlib.Path(__file__).with_name("barge_log_fixture.txt")


def load_fixture():
    sections, name = {}, None
    for line in FIXTURE.read_text().splitlines():
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            name = line[1:-1]
            sections[name] = []
        elif line and not line.startswith("#"):
            vad, mic, _play = (float(x) for x in line.split())
            sections[name].append((mic, vad))
    return sections


class FakeSd:
    """Stands in for sounddevice. A sentence 'plays' for a short real time, or until stop(). Flags two sounds at once."""

    def __init__(self, seconds=0.12):
        self.seconds, self.plays, self.overlap = seconds, [], False
        self.end, self.stopped = 0.0, True

    def _busy(self):
        return not self.stopped and time.monotonic() < self.end

    def play(self, audio, rate):
        if self._busy():
            self.overlap = True  # a second voice started while the first was still sounding
        self.plays.append(len(audio))
        self.end, self.stopped = time.monotonic() + self.seconds, False

    def wait(self):
        while self._busy():
            time.sleep(0.002)

    def stop(self):
        self.stopped = True


class Room:
    """The microphone side. user_on=False: only his echo (from the real log). user_on=True: you talk over him."""

    def __init__(self):
        data = load_fixture()
        self.echo, self.user = data["echo_only"], data["user_talks"]
        self.user_on, self.k, self.vad_now = False, 0, 0.0
        self.override = None  # (mic, vad) to force one situation, e.g. the hum
        self.open_streams, self.opened = 0, 0

    def stream(self):
        room = self

        class Stream:
            def __enter__(self):
                room.open_streams += 1
                room.opened += 1
                return self

            def __exit__(self, *a):
                room.open_streams -= 1
                return False

            def read(self, n):
                time.sleep(0.003)
                room.k += 1
                if room.override:
                    mic, room.vad_now = room.override
                else:
                    source = room.user if room.user_on else room.echo
                    mic, room.vad_now = source[room.k % len(source)]
                return np.full((n, 1), mic, dtype=np.float32), False

        return Stream()


class FakeVad:
    def __init__(self, room):
        self.room = room

    def reset(self):
        pass

    def process(self, frame):
        return self.room.vad_now


class FakeVoice:
    def synthesize(self, text):
        yield types.SimpleNamespace(audio_int16_array=np.full(2000, 3000, dtype=np.int16), sample_rate=22050)


class StreamingBrain:
    """Writes `sentences` one by one (like Gemini streaming). `during` runs after sentence number `at` (1-based)."""

    def __init__(self, scripts):
        self.scripts, self.asked, self.interrupted_with = list(scripts), [], []
        self.active = "gemini"

    def ask(self, text, on_sentence=None, timings=None):
        self.asked.append(text)
        sentences, at, during = self.scripts.pop(0)
        out = []
        for i, sentence in enumerate(sentences, 1):
            if on_sentence:
                on_sentence(sentence)  # raises Interrupted once you have talked over him
            out.append(sentence)
            if during and i == at:
                during()
            time.sleep(0.04)
        return " ".join(out)

    def mark_interrupted(self, text, heard):
        self.interrupted_with.append(heard)


class ScriptedListener:
    """Fake WakeListener: `events` lists what happens at each wake/record call."""

    def __init__(self, records, log):
        self.records, self.log, self.prefixes = list(records), log, []

    def wait_for_wake_word(self, timeout=None):
        self.log.append("wake")
        if not self.records:
            raise KeyboardInterrupt
        return True

    def record_request(self, prefix=(), backchannel=None, no_speech_timeout=None):
        self.log.append("record")
        self.prefixes.append(list(prefix))
        if not self.records:
            raise KeyboardInterrupt
        return self.records.pop(0)


def heard(seconds=1.0):
    return np.ones(int(16000 * seconds), dtype=np.float32)


class Stt:
    device = "cpu"

    def __init__(self, texts):
        self.texts = list(texts)

    def transcribe(self, audio):
        return self.texts.pop(0)


class Rig:
    """Real Speaker + real MicBarge on the fake room and fake speakers."""

    def __init__(self, sd=None, cues=None):
        self.room, self.sd = Room(), sd or FakeSd()
        self.patches = [mock.patch.object(tts, "sd", self.sd),
                        mock.patch.object(latency, "LOG_PATH", pathlib.Path(tempfile.mkdtemp()) / "latency.log"),
                        mock.patch.object(config, "FOLLOWUP_SETTLE", 0),
                        mock.patch.object(config, "FOLLOWUP_SECONDS", 8.0)]
        for p in self.patches:
            p.start()
        self.speaker = tts.Speaker(voice=FakeVoice(), engine="fake")
        self.speaker.cues = cues
        self.barge = bargein.MicBarge(vad=FakeVad(self.room), open_stream=self.room.stream, debug=False, mode="voice")

    def close(self):
        self.barge.stop()
        self.speaker.interrupt()  # nothing may still be queued when the fake speakers go away
        for p in self.patches:
            p.stop()

    def loop(self, brain, records, texts, log):
        self.listener = ScriptedListener(records, log)
        return VoiceLoop(brain, self.speaker, self.listener, Stt(texts), main.reply, self.barge, None,
                         sleep=lambda s: None, say=lambda m: log.append("state: " + m))


class Base(unittest.TestCase):
    def rig(self, **kw):
        rig = Rig(**kw)
        self.addCleanup(rig.close)
        return rig

    def run_loop(self, loop):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            loop.run()
        return out.getvalue()


class BargeInScenarios(Base):
    LONG = [f"This is sentence number {i} of a long answer." for i in range(1, 9)]

    def test_barge_in_during_a_long_answer_with_follow_ups_on(self):
        rig, log = self.rig(), []
        brain = StreamingBrain([
            (self.LONG, 2, lambda: setattr(rig.room, "user_on", True)),  # you start talking over sentence 2
            (["It is three o'clock."], 0, lambda: None),
        ])
        loop = rig.loop(brain, [heard(), heard(), np.zeros(0, dtype=np.float32)],
                        ["tell me a story", "stop, how tall is mount everest"], log)
        # the second request is recorded after the interruption: you are no longer talking over him
        original = rig.listener.record_request

        def record(prefix=(), backchannel=None, no_speech_timeout=None):
            rig.room.user_on = False
            return original(prefix, backchannel, no_speech_timeout)
        rig.listener.record_request = record
        self.run_loop(loop)

        self.assertEqual(brain.asked, ["tell me a story", "stop, how tall is mount everest"])
        states = [s for s, _ in loop.trace]
        self.assertIn((State.LISTENING, "barge-in"), loop.trace)  # no wake word needed after talking over him
        self.assertEqual(rig.listener.prefixes[1] != [], True)  # your first words are kept
        self.assertLess(len(rig.sd.plays), len(self.LONG) + 1)  # most of the long answer was never played
        self.assertFalse(rig.sd.overlap, "two sentences sounded at once = the 'two voices' bug")
        self.assertIn(State.FOLLOWUP, states)  # after the short answer the window opens...
        self.assertEqual(loop.trace[-1][0], State.IDLE)  # ...and closes on silence
        self.assertTrue(brain.interrupted_with)  # history keeps only what you heard

    def test_what_you_hear_after_barge_in_is_only_your_voice_not_his_echo(self):
        rig = self.rig()
        brain = StreamingBrain([(self.LONG, 2, lambda: setattr(rig.room, "user_on", True))])
        rig.speaker.cues = None
        with contextlib.redirect_stdout(io.StringIO()):
            main.reply(brain, "story", rig.speaker, barge=rig.barge)
        self.assertTrue(rig.barge.interrupted)
        frames = len(rig.barge.captured)
        self.assertGreater(frames, 3)
        self.assertLess(frames, bargein.KEEP_FRAMES)  # trimmed: the old echo-only frames are gone
        self.assertLess(rig.barge.stop_seconds, 1.0)

    def test_his_own_echo_alone_never_interrupts_him(self):
        rig = self.rig()
        brain = StreamingBrain([(self.LONG, 0, None)])
        with contextlib.redirect_stdout(io.StringIO()):
            answer = main.reply(brain, "story", rig.speaker, barge=rig.barge)
        self.assertFalse(rig.barge.interrupted)
        self.assertEqual(len(rig.sd.plays), len(self.LONG))
        self.assertTrue(answer)

    def test_talking_over_a_confirmation_question_is_the_answer(self):
        rig = self.rig()
        asked, prefixes = [], []

        def listen(prefix=()):
            prefixes.append(len(prefix))
            return heard()

        def during_tool():
            confirm.set_confirmer(main.voice_confirmer(listen, Stt(["yes"]), rig.speaker, rig.barge))
            rig.room.user_on = True  # you say "yes" while he is still asking
            asked.append(confirm.ask("Open Notepad?"))
            rig.room.user_on = False

        class AskingBrain(StreamingBrain):
            def ask(self, text, on_sentence=None, timings=None):
                confirm.begin_turn()
                try:
                    return super().ask(text, on_sentence, timings)
                finally:
                    confirm.end_turn()
        brain = AskingBrain([(["Let me check.", "Done."], 1, during_tool)])
        with contextlib.redirect_stdout(io.StringIO()):
            answer = main.reply(brain, "please draft a note in notepad and open it", rig.speaker, barge=rig.barge)
        self.addCleanup(confirm.set_confirmer, None)
        self.assertEqual(asked, [True])  # the "yes" was understood
        self.assertGreater(prefixes[0], 0)  # recording carried on from what you had already said
        self.assertFalse(rig.barge.interrupted)  # the reply was NOT treated as interrupted: it goes on after the answer
        self.assertEqual(answer, "Let me check. Done.")
        self.assertEqual(rig.speaker.played_text(), "Done.")  # the rest of the reply still plays after the question was cut
        self.assertFalse(rig.sd.overlap)

    def test_an_answer_given_after_the_question_works_as_before(self):
        rig = self.rig()
        asked, prefixes = [], []

        def listen(prefix=()):
            prefixes.append(len(prefix))
            return heard()

        def during_tool():
            confirm.set_confirmer(main.voice_confirmer(listen, Stt(["yes"]), rig.speaker, rig.barge))
            asked.append(confirm.ask("Open Notepad?"))  # you stay quiet until he has finished asking

        class AskingBrain(StreamingBrain):
            def ask(self, text, on_sentence=None, timings=None):
                confirm.begin_turn()
                try:
                    return super().ask(text, on_sentence, timings)
                finally:
                    confirm.end_turn()
        brain = AskingBrain([(["Let me check.", "Done."], 1, during_tool)])
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(config, "FOLLOWUP_SETTLE", 0):
            main.reply(brain, "please draft a note in notepad and open it", rig.speaker, barge=rig.barge)
        self.addCleanup(confirm.set_confirmer, None)
        self.assertEqual((asked, prefixes), ([True], [0]))
        self.assertFalse(rig.barge.interrupted)

    def test_the_barge_watcher_lets_go_of_the_mic_once_the_question_is_over(self):
        rig = self.rig()
        confirm._asking = True
        self.addCleanup(setattr, confirm, "_asking", False)
        rig.barge.start(rig.speaker)  # nothing is being said: a question is open but the voice is silent
        time.sleep(0.12)
        self.assertEqual(rig.room.open_streams, 0)  # the confirmer owns the mic, nobody else reads it
        self.assertFalse(rig.barge.interrupted)
        confirm._asking = False
        rig.barge.stop()

    def test_the_thinking_hum_and_the_chime_are_not_you(self):
        class Sd:
            def OutputStream(self, **kw):
                return types.SimpleNamespace(start=lambda: None, stop=lambda: None, close=lambda: None)

            def play(self, *a):
                pass

            def wait(self):
                pass
        cues = sounds.Cues(sd=Sd(), chime=True, thinking=True)
        rig = self.rig(cues=cues)
        rig.room.override = (0.02, 0.99)  # worst case: the hum reaches the mic loud and the detector is sure it is speech
        slow = FakeVoice()
        slow.synthesize = lambda text: (time.sleep(0.4), FakeVoice.synthesize(slow, text))[1]  # his first word is still being made
        rig.speaker.voice = slow
        cues.start_thinking()
        rig.speaker.speak("One. Two. Three. Four. Five. Six.")
        rig.barge.start(rig.speaker)
        time.sleep(0.25)
        self.assertTrue(cues.thinking)
        self.assertFalse(rig.barge.interrupted)  # while the hum plays, nothing counts as you
        rig.barge.stop()

    def test_the_ding_starts_first_and_does_not_make_the_mic_wait(self):
        rig, log = self.rig(), []
        cues = types.SimpleNamespace(chime_async=lambda: log.append("chime"), start_thinking=lambda: None,
                                     stop_thinking=lambda: None, thinking=False)
        rig.speaker.cues = cues
        brain = StreamingBrain([(["Hi."], 0, None)])
        loop = rig.loop(brain, [heard(), np.zeros(0, dtype=np.float32)], ["hello"], log)
        self.run_loop(loop)
        wake, chime, record = log.index("wake"), log.index("chime"), log.index("record")
        self.assertLess(wake, chime)
        self.assertLess(chime, record)


class WakeScenarios(Base):
    def test_follow_up_then_idle_then_wake_works_first_try(self):
        rig, log = self.rig(), []
        brain = StreamingBrain([(["It is three."], 0, None), (["Good evening."], 0, None)])
        loop = rig.loop(brain, [heard(), np.zeros(0, dtype=np.float32), heard(), np.zeros(0, dtype=np.float32)],
                        ["how tall is mount everest", "hello there"], log)
        self.run_loop(loop)
        path = [s for s, _ in loop.trace]
        self.assertEqual(path, [State.IDLE, State.LISTENING, State.THINKING, State.REPLYING, State.FOLLOWUP, State.IDLE,
                                State.LISTENING, State.THINKING, State.REPLYING, State.FOLLOWUP, State.IDLE])
        self.assertEqual(log.count("wake"), 3)  # waiting again after each window closed

    def test_hey_jarvis_inside_the_window_is_a_wake_word_not_a_question(self):
        rig, log = self.rig(), []
        brain = StreamingBrain([(["It is three."], 0, None), (["Rain tomorrow."], 0, None)])
        loop = rig.loop(brain, [heard(), heard(), heard(), np.zeros(0, dtype=np.float32)],
                        ["how tall is mount everest", "Hey Jarvis.", "what is the weather"], log)
        self.run_loop(loop)
        self.assertEqual(brain.asked, ["how tall is mount everest", "what is the weather"])  # "Hey Jarvis." was never sent to the model
        self.assertEqual((State.LISTENING, "wake word heard by the recorder") in loop.trace, True)

    def test_hey_jarvis_with_the_request_in_one_breath(self):
        rig, log = self.rig(), []
        brain = StreamingBrain([(["It is three."], 0, None)])
        loop = rig.loop(brain, [heard(), np.zeros(0, dtype=np.float32)], ["Hey Jarvis, how tall is mount everest?"], log)
        self.run_loop(loop)
        self.assertEqual(brain.asked, ["how tall is mount everest?"])

    def test_a_follow_up_recording_too_quiet_to_be_you_is_dropped_without_asking_whisper(self):
        rig, log = self.rig(), []
        brain = StreamingBrain([(["It is three."], 0, None)])
        quiet = np.full(16000, 0.001, dtype=np.float32)  # his fading echo: far below your voice
        loop = rig.loop(brain, [heard(), quiet], ["how tall is mount everest"], log)  # a second transcribe() would raise IndexError
        self.run_loop(loop)
        self.assertEqual(brain.asked, ["how tall is mount everest"])
        self.assertTrue(any("too quiet to be you" in line for line in log))

    def test_what_whisper_heard_is_written_to_the_log(self):
        rig, log = self.rig(), []
        brain = StreamingBrain([(["It is three."], 0, None)])
        loop = rig.loop(brain, [heard(), np.zeros(0, dtype=np.float32)], ["how tall is mount everest"], log)
        self.run_loop(loop)
        self.assertTrue(any("heard 'how tall is mount everest'" in line for line in log))

    def test_the_beep_cue_fires_when_the_follow_up_window_opens(self):
        rig, log = self.rig(), []
        brain = StreamingBrain([(["It is three."], 0, None)])
        loop = rig.loop(brain, [heard(), np.zeros(0, dtype=np.float32)], ["how tall is mount everest"], log)
        loop.on_window_open = lambda: log.append("beep")
        self.run_loop(loop)
        window = next(i for i, l in enumerate(log) if "follow-up window open" in l)
        self.assertEqual(log[window + 1], "beep")  # after the settle delay, right before the mic opens
        self.assertEqual(log[window + 2], "record")

    def test_a_ding_does_not_hold_the_mic_back(self):
        calls = []

        class Sd:
            def play(self, *a):
                calls.append("play")

            def wait(self):
                calls.append("wait")
        cues = sounds.Cues(sd=Sd(), chime=True, thinking=False)
        cues.chime_async()
        self.assertEqual(calls, ["play"])  # no wait: the recorder opens while it sounds

    def test_strip_wake(self):
        self.assertEqual(followup.strip_wake("Hey Jarvis."), ("", True))
        self.assertEqual(followup.strip_wake("hey jarvis, open notepad"), ("open notepad", True))
        self.assertEqual(followup.strip_wake("what is jarvis"), ("what is jarvis", False))
        self.assertEqual(followup.strip_wake("Jarvis how tall is mount everest"), ("how tall is mount everest", True))

    def test_every_way_into_idle_clears_a_stale_interruption(self):
        rig, log = self.rig(), []
        loop = rig.loop(StreamingBrain([]), [], [], log)
        loop.prefix = [np.ones(512)]
        loop._enter(State.IDLE, "test")
        self.assertIsNone(loop.prefix)  # an old barge-in prefix must not leak into the next wake-word request

    def test_the_hum_is_always_off_when_the_mic_is_open(self):
        rig, log = self.rig(), []
        calls = []
        cues = types.SimpleNamespace(chime=lambda: None, start_thinking=lambda: calls.append("on"),
                                     stop_thinking=lambda: calls.append("off"), thinking=False)
        rig.speaker.cues = cues
        brain = StreamingBrain([(["Hi."], 0, None)])
        loop = rig.loop(brain, [heard(), np.zeros(0, dtype=np.float32)], ["hello"], log)
        self.run_loop(loop)
        self.assertEqual(calls[0:1], ["off"])
        self.assertIn("on", calls)
        self.assertEqual(calls[-1], "off")


class RealWakeListenerTests(unittest.TestCase):
    """The real WakeListener with a fake model: quiet speech must still wake it, and every wait starts clean."""

    def make(self, gain):
        from jarvis import wake
        listener = object.__new__(wake.WakeListener)
        self.resets = []
        peak_of = lambda block: float(np.max(np.abs(block)))

        class Model:
            def reset(inner):
                self.resets.append("model")

            def predict(inner, block):
                self.heard_peak = peak_of(block)
                return {"hey_jarvis": min(1.0, peak_of(block) / 6000)}  # louder = surer, like the real model
        listener.wake = Model()
        listener.vad = types.SimpleNamespace(reset=lambda: self.resets.append("vad"), process=lambda frame: 0.9)
        from jarvis.gain import AutoGain
        listener.gain = AutoGain() if gain is None else None
        listener.fixed_gain = gain
        listener.last_score, listener.log = 0.0, lambda m: None
        return wake, listener

    def run_wait(self, wake, listener, amplitude):
        block = np.full((wake.VAD_BLOCK, 1), amplitude / 32768.0, dtype=np.float32)  # the mic gives 32 ms float frames

        class Stream:
            def __enter__(s):
                return s

            def __exit__(s, *a):
                return False

            def read(s, n):
                return block, False
        with mock.patch.object(wake.sd, "InputStream", lambda **kw: Stream(), create=True):
            return listener.wait_for_wake_word(timeout=1.0)

    def test_on_listening_fires_only_after_the_mic_opened(self):
        wake, listener = self.make(gain=1.0)
        order = []

        class Stream:
            def __enter__(s):
                order.append("open")
                return s

            def __exit__(s, *a):
                return False

            def read(s, n):
                order.append("read")
                return np.zeros((wake.VAD_BLOCK, 1), dtype=np.float32), False
        with mock.patch.object(wake.sd, "InputStream", lambda **kw: Stream(), create=True):
            listener.wait_for_wake_word(timeout=0.05, on_listening=lambda: order.append("beep"))
        self.assertEqual(order[:3], ["open", "beep", "read"])  # beep = "talk now", so never before the mic is open

    def test_quiet_voice_wakes_it_first_time_with_auto_gain(self):
        wake, listener = self.make(gain=None)
        self.assertTrue(self.run_wait(wake, listener, 1000))  # your real mic: peaks around 1000 of 32768
        self.assertGreater(self.heard_peak, 5000)

    def test_without_gain_the_same_quiet_voice_is_ignored(self):
        wake, listener = self.make(gain=1.0)
        self.assertFalse(self.run_wait(wake, listener, 1000))  # this is the "say it twice" situation

    def test_a_weak_real_score_no_longer_wakes_by_the_model_alone(self):
        # The user asked for fewer false wakes, so the threshold went 0.30 -> 0.50. His real best scores on the PC were
        # 0.83 0.55 0.94 0.50 0.38 0.39 0.45 0.33 0.58 0.37: five of ten were BELOW 0.50. That is the price; Whisper hearing
        # "jarvis" (WAKE_WORDS) is the backup for those, and data/wake-triggers.csv shows whether to lower it again.
        wake, listener = self.make(gain=1.0)
        listener.wake.predict = lambda block: {"hey_jarvis": 0.38}
        self.assertFalse(self.run_wait(wake, listener, 1000))
        self.assertEqual(config.WAKE_THRESHOLD, 0.50)
        real = [0.83, 0.55, 0.94, 0.50, 0.38, 0.39, 0.45, 0.33, 0.58, 0.37]
        self.assertEqual(sum(score >= config.WAKE_THRESHOLD for score in real), 5)

    def test_a_lone_medium_spike_is_not_a_wake_but_two_blocks_in_a_row_are(self):
        wake, listener = self.make(gain=1.0)
        import itertools
        scores = itertools.cycle([0.55, 0.1])
        listener.wake.predict = lambda block: {"hey_jarvis": next(scores)}
        self.assertFalse(self.run_wait(wake, listener, 1000))  # spikes never touch twice in a row
        wake, listener = self.make(gain=1.0)
        scores = itertools.chain([0.1, 0.55, 0.55], itertools.repeat(0.0))
        listener.wake.predict = lambda block: {"hey_jarvis": next(scores)}
        self.assertTrue(self.run_wait(wake, listener, 1000))

    def test_every_wait_re_arms_the_model_and_the_voice_detector(self):
        wake, listener = self.make(gain=None)
        self.run_wait(wake, listener, 1000)
        self.assertEqual(self.resets, ["model", "vad"])

    def test_auto_gain_never_amplifies_loud_audio_and_never_wraps(self):
        from jarvis.gain import AutoGain
        g = AutoGain()
        loud = np.full(1280, 20000, dtype=np.int16)
        self.assertTrue(np.array_equal(g.apply(loud), loud))
        quiet = AutoGain().apply(np.full(1280, 30000, dtype=np.int16))
        self.assertTrue(np.all(quiet == 30000))
        g = AutoGain(max_gain=8)
        boosted = g.apply(np.full(1280, 1000, dtype=np.int16))
        self.assertEqual(int(boosted[0]), 8000)
        self.assertLessEqual(int(np.max(g.apply(np.full(1280, 4500, dtype=np.int16)))), 32767)

    def test_a_silent_room_is_not_boosted_to_the_maximum(self):
        from jarvis.gain import AutoGain
        g = AutoGain()
        g.apply(np.full(1280, 50, dtype=np.int16))
        self.assertLessEqual(g.gain, 16.0 + 1e-9)
        self.assertLessEqual(int(np.max(g.apply(np.full(1280, 50, dtype=np.int16)))), 50 * 16)


class FakeBackend:
    def __init__(self, name, sentences, fail_after=None, fail=False):
        self.name, self.sentences, self.fail_after, self.fail = name, sentences, fail_after, fail

    def load_history(self):
        pass

    def ask(self, text, on_sentence=None, timings=None):
        if self.fail:
            raise RuntimeError("no network")
        for i, s in enumerate(self.sentences):
            if on_sentence:
                on_sentence(s)
            if self.fail_after is not None and i + 1 >= self.fail_after:
                raise RuntimeError("connection dropped")
        return " ".join(self.sentences)


def make_brain(*backends):
    b = object.__new__(brain_module.Brain)
    b.backends, b.active = list(backends), backends[0].name
    b.asked_last_turn = b.saved_last_turn = False
    b.timings = {}
    b.clock, b._down, b.notice = time.monotonic, {}, print  # what Brain.__init__ sets up
    return b


class BackendScenarios(Base):
    def test_offline_path_answers_and_is_spoken(self):
        rig = self.rig()
        brain = make_brain(FakeBackend("gemini", [], fail=True), FakeBackend("ollama", ["Two plus two is four."]))
        with contextlib.redirect_stdout(io.StringIO()):
            answer = main.reply(brain, "what is two plus two", rig.speaker, barge=rig.barge)
        self.assertEqual(answer, "Two plus two is four.")
        self.assertEqual(brain.active, "ollama")
        self.assertEqual(len(rig.sd.plays), 2)  # one sentence saying why Gemini failed, then the answer
        self.assertTrue(rig.speaker.played_text().startswith("Gemini isn't working because"))

    def test_a_dropped_connection_after_he_started_talking_does_not_start_the_answer_again(self):
        rig = self.rig()
        brain = make_brain(FakeBackend("gemini", ["First half.", "Second half."], fail_after=1),
                           FakeBackend("ollama", ["A whole new answer."]))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            answer = main.reply(brain, "q", rig.speaker, barge=rig.barge)
        self.assertIsNone(answer)
        self.assertIn("stopped half-way", out.getvalue())
        # no second voice with another answer: only the one sentence saying what went wrong follows
        self.assertEqual(rig.speaker.played_text(), "First half. " + health.sentence(RuntimeError("")))

    def test_follow_up_window_opens_after_an_offline_answer_too(self):
        rig, log = self.rig(), []
        brain = make_brain(FakeBackend("ollama", ["Hello there."]))
        loop = rig.loop(brain, [heard(), np.zeros(0, dtype=np.float32)], ["hi"], log)
        self.run_loop(loop)
        self.assertIn(State.FOLLOWUP, [s for s, _ in loop.trace])


class AvatarScenarios(Base):
    def test_mouth_follows_his_voice_and_closes_when_he_is_cut_off(self):
        rig = self.rig(sd=FakeSd(seconds=0.3))
        clock = [0.0]
        face = avatar.Face(rig.speaker.playback_rms, clock=lambda: clock[0])
        rig.speaker.speak("A sentence long enough to hear.")
        deadline = time.time() + 2
        while rig.speaker.playback_rms() == 0 and time.time() < deadline:
            time.sleep(0.002)
        opened = 0.0
        for _ in range(10):
            clock[0] += 0.05
            opened = face.state()["mouth"]
        self.assertGreater(opened, 0.3)
        rig.speaker.interrupt()
        for _ in range(30):
            clock[0] += 0.05
            closed = face.state()["mouth"]
        self.assertLess(closed, 0.05)

    def test_avatar_off_or_failing_changes_nothing_about_the_loop(self):
        self.assertIsNone(avatar.start(None, log=lambda m: None))  # --mute: no avatar, no crash
        rig, log = self.rig(), []

        def broken_browser(url):
            raise RuntimeError("no browser")
        started = avatar.start(rig.speaker, open_browser=broken_browser, log=lambda m: None)
        self.assertIsNone(started)  # any failure is one line, never an exception
        brain = StreamingBrain([(["Hi."], 0, None)])
        loop = rig.loop(brain, [heard(), np.zeros(0, dtype=np.float32)], ["hello"], log)
        self.run_loop(loop)
        self.assertEqual(brain.asked, ["hello"])

    def test_avatar_on_does_not_disturb_barge_in(self):
        rig = self.rig()
        started = avatar.start(rig.speaker, open_browser=lambda url: True, log=lambda m: None)
        self.addCleanup(lambda: started and started.close())
        self.assertIsNotNone(started)
        brain = StreamingBrain([(BargeInScenarios.LONG, 2, lambda: setattr(rig.room, "user_on", True))])
        with contextlib.redirect_stdout(io.StringIO()):
            main.reply(brain, "story", rig.speaker, barge=rig.barge)
        self.assertTrue(rig.barge.interrupted)


class MemoryRestoreScenario(Base):
    def test_restored_history_never_replays_an_old_action(self):
        from jarvis import memory
        memory.clear_messages()
        memory.save_message("user", "open notepad", True)
        memory.save_message("model", "Done.", True)
        memory.save_message("user", "how tall is mount everest", False)
        memory.save_message("model", "Three.", False)
        self.assertEqual(memory.recent_messages(), [("user", "how tall is mount everest"), ("model", "Three.")])
        brain = make_brain(FakeBackend("gemini", ["x"]))
        brain.mark_interrupted("q", "heard")  # no crash with fakes that have no history of their own
        memory.clear_messages()


class DetectorResetRules(unittest.TestCase):
    def test_a_new_reply_starts_with_a_clean_echo_estimate(self):
        room = Room()
        barge = bargein.MicBarge(vad=FakeVad(room), open_stream=room.stream, debug=False, mode="voice")
        for _ in range(20):
            barge.detector.feed(0.03, 0.2, 0.1)  # a previous reply learned a loud echo
        self.assertGreater(len(barge.detector.ratios), 0)
        speaker = types.SimpleNamespace(is_speaking=lambda: False, playback_rms=lambda: 0.0)
        barge.start(speaker)
        barge.stop()
        self.assertEqual(len(barge.detector.ratios), 0)
        self.assertFalse(barge.interrupted)
        self.assertEqual(barge.captured, [])

    def test_silence_between_sentences_forgets_the_echo_estimate(self):
        room = Room()
        barge = bargein.MicBarge(vad=FakeVad(room), open_stream=room.stream, debug=False, mode="voice")
        state = {"speaking": True}
        speaker = types.SimpleNamespace(is_speaking=lambda: state["speaking"], playback_rms=lambda: 0.1)
        barge.start(speaker)
        time.sleep(0.1)
        state["speaking"] = False
        time.sleep(0.05)
        barge.stop()
        self.assertEqual(len(barge.detector.ratios), 0)


if __name__ == "__main__":
    unittest.main()
