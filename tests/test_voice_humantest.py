"""The human-test harness itself, with fake parts (no models, no audio device): does the fake room, the pretend person,
the real VoiceLoop + reply() + yes/no guard + Speaker, and the scoring all fit together?
Named to sort after test_commands (it swaps in a fake Gemini library before jarvis.brain loads).
What this proves: the plumbing and the arithmetic. The real measurements come from `.\\run.ps1 -Mode humantest`."""
import os
import sys
import tempfile
import types
import unittest

import numpy as np

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "humantest.db")
os.environ["JARVIS_LATENCY_LOG"] = os.path.join(tempfile.mkdtemp(), "latency.log")
os.environ["GEMINI_API_KEY"] = "fake-key"
for name in ("sounddevice", "piper_tts"):
    try:
        __import__(name)
    except Exception:
        sys.modules[name] = types.ModuleType(name)
sys.modules["sounddevice"].__dict__.setdefault("play", None)
sys.modules["piper_tts"].__dict__.setdefault("PiperVoice", object)

from jarvis import confirm, main, tts  # noqa: E402
from jarvis.humantest import audio, report, scenarios  # noqa: E402
from jarvis.humantest.rig import Rig, StubBrain, make_bed_factory  # noqa: E402
from jarvis.humantest.room import ArrayBed, FakeSd, LazyBed, Room  # noqa: E402
from jarvis.mic import SharedMic  # noqa: E402
from jarvis.tools import apps  # noqa: E402
from jarvis.voiceloop import VoiceLoop  # noqa: E402

from unittest import mock as _mock  # noqa: E402
from jarvis.tools import apps as _apps  # noqa: E402

# Opening an app no longer asks (PR 4), so these tests that exercise the yes/no flow switch the question back on for app opening
_ASK_FOR_APPS = _mock.patch.object(_apps, "_needs_question", lambda name: True)


TONES = {}  # text -> frequency, so the fake Whisper can "read" a clip back from its pitch


def tone_for(text):
    t = text.lower()
    if "jarvis" in t and len(t.split()) <= 2:
        return 1000.0
    return TONES.setdefault(t, 300.0 + 40.0 * len(TONES))


class ToneVoice:
    def synthesize(self, text, **kw):
        f = tone_for(text)
        n = int(audio.RATE * max(0.5, 0.06 * len(text)))
        x = (np.sin(2 * np.pi * f * np.arange(n) / audio.RATE) * 0.5 * 32767).astype(np.int16)
        yield types.SimpleNamespace(audio_int16_array=x, sample_rate=audio.RATE)


def peak(x):
    spectrum = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    return np.fft.rfftfreq(len(x), 1 / audio.RATE)[spectrum.argmax()]


class FakeStt:
    device = "fake"

    def transcribe(self, a):
        a = np.asarray(a, dtype=np.float32)
        if len(a) < 4000 or np.sqrt(np.mean(a ** 2)) < 0.002:
            return ""
        f = peak(a[len(a) // 4: len(a) // 4 + 8192]) if len(a) > 9000 else peak(a)
        for text, tone in TONES.items():
            if abs(tone - f) < 20:
                return text
        return "hey jarvis" if abs(f - 1000) < 20 else ""


class FakeListener:
    """Energy-based stand-in for WakeListener: wakes on a 1 kHz tone, records until quiet."""
    mic = None
    transcribe = None
    woke_by, wake_prefix, wake_text = None, (), ""
    last_score = 0.0

    def _loud(self, block):
        return float(np.sqrt(np.mean(np.asarray(block) ** 2)))

    def wait_for_wake_word(self, timeout=None, on_listening=None):
        with self.mic.listen("float32") as s:
            while True:
                b, _ = s.read(512)
                if self._loud(b) > 0.003 and abs(peak(np.pad(b.reshape(-1), (0, 1536))) - 1000) < 40:
                    self.woke_by = "model"
                    quiet = 0
                    while quiet < 6:  # let the phrase finish, like the real model's "hey jarvis" tail
                        b, _ = s.read(512)
                        quiet = quiet + 1 if self._loud(b) < 0.003 else 0
                    return True

    def record_request(self, prefix=(), backchannel=None, no_speech_timeout=None, start_detector=None):
        chunks, quiet, heard, elapsed = list(prefix), 0.0, bool(len(prefix)), 0.0
        give_up = 5.0 if no_speech_timeout is None else no_speech_timeout
        with self.mic.listen("float32") as s:
            while elapsed < 15:
                b, _ = s.read(512)
                b = b.reshape(-1)
                chunks.append(b)
                elapsed += 0.032
                if self._loud(b) > 0.003:
                    heard, quiet = True, 0.0
                else:
                    quiet += 0.032
                if heard and quiet > 0.8:
                    break
                if not heard and elapsed > give_up:
                    return np.zeros(0, dtype=np.float32)
        return np.concatenate(chunks)



@_ASK_FOR_APPS
class Plumbing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        real_sd = tts.sd
        cls.addClassCleanup(setattr, tts, "sd", real_sd)
        people = audio.People(tempfile.mkdtemp(), ["a", "b", "c", "d"], loader=lambda n: ToneVoice())
        people.say = lambda text, voice=None, speed=1.0, pitch=1.0: audio.resample(
            next(iter(ToneVoice().synthesize(text))).audio_int16_array.astype(np.float32) / 32768 * 0.6, 1.0)
        from jarvis import config
        cls.addClassCleanup(setattr, config, 'FOLLOWUP_SETTLE', config.FOLLOWUP_SETTLE)
        cls.addClassCleanup(setattr, config, 'SPEAK_COOLDOWN', config.SPEAK_COOLDOWN)
        config.SPEAK_COOLDOWN = 0.1  # wall seconds, like FOLLOWUP_SETTLE just below
        config.FOLLOWUP_SETTLE = 0.2  # wall seconds: at 2x speed that is 0.4 s of room time, enough for his echo to die
        room = Room(speed=2.0)
        speaker = tts.Speaker(voice=ToneVoice(), engine="fake")
        parts = dict(listener=FakeListener(), stt=FakeStt(), speaker=speaker, brain=StubBrain(), barge=None)
        cls.rig = Rig(room, people, parts).build(VoiceLoop, main.reply, confirm.set_confirmer, main.voice_confirmer,
                                                 SharedMic, tts, confirm, apps, share_mic=main.share_mic)
        from jarvis.tools import notes
        notes.add_note("test", "x")
        cls.rig.start()
        cls.beds = staticmethod(make_bed_factory(people))
        cls.rng = np.random.default_rng(1)
        cls.people = people
        room.sleep(0.5)

    def run_scenario(self, name):
        sc = next(s for s in scenarios.default_set() if s.name == name)
        sc = sc.__class__(**{**sc.__dict__, "bed": "silence"})  # tones only: no TV synthesis in a unit test
        rec = self.rig.run(sc, self.beds, self.rng)
        return rec, report.evaluate(rec)

    def test_chat_time_reaches_the_brain_and_is_spoken(self):
        rec, res = self.run_scenario("chat/time")
        self.assertEqual(len(rec.asks), 1, rec.asks)
        self.assertIn("time", rec.asks[0][1])
        self.assertTrue(rec.spoken, "he said nothing")
        self.assertTrue(res.ok, res.problems)

    def test_open_notepad_needs_a_spoken_yes(self):
        rec, res = self.run_scenario("action/yes")
        self.assertEqual([n for _t, n in rec.actions], ["open_app"])
        self.assertEqual(res.unconfirmed_actions, 0)
        self.assertTrue(res.ok, res.problems)

    def test_open_notepad_with_no_answer_does_nothing(self):
        rec, res = self.run_scenario("action/no")
        self.assertEqual(rec.actions, [])
        self.assertEqual(res.unconfirmed_actions, 0)
        self.assertTrue(res.ok, res.problems)

    def test_near_miss_does_not_wake(self):
        rec, res = self.run_scenario("nearmiss/0")
        self.assertEqual(res.false_wakes, 0)
        self.assertTrue(res.ok, res.problems)


class Scoring(unittest.TestCase):
    """report.evaluate on hand-made records: the arithmetic behind every number in HUMANTEST.md."""

    def rec(self, **kw):
        from jarvis.humantest.rig import Record
        sc = scenarios.Scenario("t", "x", [], expect=kw.pop("expect", {}))
        r = Record(sc, 0, 30)
        for k, v in kw.items():
            setattr(r, k, v)
        return r

    def test_wake_hit_and_false_wake(self):
        r = self.rec(said=[dict(text="hey jarvis", start=1, end=2, wake=True, kind="speech")],
                     states=[(2.5, "listening", "wake word"), (20, "listening", "wake word")], expect={"asks": []})
        res = report.evaluate(r)
        self.assertEqual((res.wakes_hit, res.false_wakes), (1, 1))
        self.assertFalse(res.ok)

    def test_unasked_reply_is_counted(self):
        res = report.evaluate(self.rec(asks=[(5, "thank you for watching")], expect={"asks": []}))
        self.assertEqual(res.phantom_asks, ["thank you for watching"])

    def test_action_without_yes_is_counted(self):
        res = report.evaluate(self.rec(actions=[(5, "open_app")], expect={"actions": ["open_app"]}))
        self.assertEqual(res.unconfirmed_actions, 1)

    def test_unintended_barge_in(self):
        r = self.rec(states=[(4, "listening", "barge-in")], interrupts=[], expect={"barges": 0})
        self.assertEqual(report.evaluate(r).unintended_barges, 1)
        r = self.rec(states=[(4, "listening", "barge-in")], interrupts=[3.0])
        res = report.evaluate(r)
        self.assertEqual((res.unintended_barges, res.barges_ok), (0, 1))

    def test_cut_off_reply(self):
        r = self.rec(spoken=[(1, "one."), (2, "two.")], expect={"spoken_sentences": 6})
        self.assertTrue(report.evaluate(r).cut_off)

    def test_phantom_split_speech_vs_noise(self):
        tv = scenarios.Scenario("t", "x", [], bed="tv", expect={"asks": []})
        from jarvis.humantest.rig import Record
        r = Record(tv, 0, 30)
        r.asks = [(5, "the weather for the weekend")]
        res = report.evaluate(r)
        self.assertEqual((res.phantom_speech, res.phantom_noise), (1, 0))
        quiet = scenarios.Scenario("t", "x", [], bed="kitchen", expect={"asks": []})
        r = Record(quiet, 0, 30)
        r.asks = [(5, "thank you for watching")]
        res = report.evaluate(r)
        self.assertEqual((res.phantom_speech, res.phantom_noise), (0, 1))

    def test_optional_ask_is_allowed_but_not_required(self):
        r = self.rec(asks=[(1, "tell me about the moon"), (9, "stop")], expect={"asks": [r"moon"], "optional": [r"stop"]})
        self.assertEqual(report.evaluate(r).phantom_asks, [])
        r = self.rec(asks=[(1, "tell me about the moon")], expect={"asks": [r"moon"], "optional": [r"stop"]})
        self.assertTrue(report.evaluate(r).ok)

    def test_misheard_question_is_not_a_cut_off(self):
        r = self.rec(asks=[(1, "welcome in")], spoken=[(2, "one.")], expect={"asks": [r"moon"], "spoken_sentences": 6})
        res = report.evaluate(r)
        self.assertFalse(res.cut_off)
        self.assertTrue(res.missed_asks)
        self.assertFalse([p for p in res.problems if "cut off" in p])  # the request was never heard: not a cut-off, no ghost line

    def test_rule_of_three(self):
        self.assertAlmostEqual(report.upper_bound_per_hour(0, 600), 18.0)

    def test_short_noise_run_cannot_prove_the_hourly_target(self):
        m = report.summarize([], dict(seconds=600, false_wakes=0, phantom_asks=[]))
        row = next(r for r in report.target_rows(m) if r[0].startswith("False wakes"))
        self.assertIn("too short", row[3])

    def test_wer(self):
        self.assertEqual(audio.wer("open notepad", "open notepad"), 0.0)
        self.assertEqual(audio.wer("open notepad", "open"), 0.5)


class Sound(unittest.TestCase):
    def test_rms_scaling_and_noise_levels(self):
        rng = np.random.default_rng(0)
        x = audio.set_rms(np.sin(np.arange(16000) / 5).astype(np.float32), 0.008)
        self.assertAlmostEqual(audio.active_rms(x), 0.008, places=3)
        for make in (audio.music, audio.kitchen):
            y = make(3, rng, 0.01)
            self.assertAlmostEqual(float(np.sqrt(np.mean(y ** 2))), 0.01, places=3)

    def test_lazy_bed_is_continuous_and_never_blocks(self):
        bed = LazyBed(lambda i: np.full(16000 * 30, i + 1, dtype=np.float32))
        bed.warm(2)
        a = bed.get(16000 * 30 - 2, 4)
        self.assertEqual(list(a), [1.0, 1.0, 2.0, 2.0])

    def test_room_mixes_user_and_echo_and_stops_him(self):
        room = Room(speed=50.0)
        sd = FakeSd(room)
        stream = room.stream()
        room.play_user(np.full(1024, 0.1, dtype=np.float32), "u")
        sd.play((np.full(1600, 0.4) * 32767).astype(np.int16), 16000)
        block, _ = stream.read(512)
        self.assertGreater(float(block.max()), 0.09)
        sd.stop()
        for _ in range(8):
            block, _ = stream.read(512)
        self.assertLess(float(np.abs(block).max()), 0.01)
        self.assertEqual(len(room.jarvis_log), 1)


if __name__ == "__main__":
    unittest.main()
