"""Speaker lock (jarvis/speakerid.py): only the enrolled voice is answered. All with fakes: no mic, speakers, GPU or network.
A fake "embedder" tells two voices apart by loudness, so the rules around it (threshold, short clips, the loop, the
yes/no question, the live stream gate, enrolment) are tested exactly. The real model is tested at the end if it is downloaded."""
import contextlib
import io
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "speaker.db")
os.environ["JARVIS_LATENCY_LOG"] = os.path.join(tempfile.mkdtemp(), "latency.log")
os.environ["GEMINI_API_KEY"] = "fake-key"
for name in ("sounddevice", "piper_tts"):
    try:
        __import__(name)
    except Exception:
        sys.modules[name] = types.ModuleType(name)
sys.modules["sounddevice"].__dict__.setdefault("play", None)
sys.modules["piper_tts"].__dict__.setdefault("PiperVoice", object)

from jarvis import config, confirm, enrol, main, speakerid  # noqa: E402

ME, OTHER = np.array([1.0, 0.0], np.float32), np.array([0.0, 1.0], np.float32)


def speech(seconds=1.5, level=0.2, rate=16000):
    """Steady noise-like audio at `level` RMS. The fake embedder calls level >= 0.15 "me", quieter "other"."""
    return (np.random.default_rng(1).standard_normal(int(seconds * rate)) * level).astype(np.float32)


class FakeEmbedder:
    def embed(self, audio):
        if speakerid.voiced_only(audio)[1] < config.SPEAKER_MIN_SPEECH:
            return None
        voiced = speakerid.voiced_only(audio)[0]
        return ME if float(np.sqrt(np.mean(voiced ** 2))) >= 0.15 else OTHER


def verifier(threshold=0.5):
    log = Path(tempfile.mkdtemp()) / "scores.csv"
    return speakerid.Verifier(FakeEmbedder(), np.stack([ME]), threshold, log_path=log)


class CoreTests(unittest.TestCase):
    def test_a_quiet_voice_is_lifted_not_changed(self):
        quiet, loud = speech(level=0.005), speech(level=0.3)
        a, b = (speakerid.normalise(speakerid.voiced_only(x)[0]) for x in (quiet, loud))
        self.assertAlmostEqual(float(np.sqrt(np.mean(a ** 2))), speakerid.TARGET_RMS, places=2)
        self.assertTrue(np.allclose(a, b, atol=1e-3))  # same shape, same loudness: the network sees the same thing

    def test_silence_between_words_is_cut_out(self):
        audio = np.concatenate([speech(1.0, 0.1), np.zeros(16000, np.float32), speech(1.0, 0.1)])
        self.assertAlmostEqual(speakerid.voiced_only(audio)[1], 2.0, delta=0.1)

    def test_your_voice_passes_and_another_is_dropped(self):
        v = verifier()
        self.assertTrue(v.check(speech(level=0.2), "request").ok)
        other = v.check(speech(level=0.05), "request")
        self.assertFalse(other.ok)
        self.assertEqual(other.reason, "not_you")

    def test_too_little_speech_cannot_be_checked_and_is_dropped(self):
        who = verifier().check(speech(0.1, 0.2), "request")
        self.assertFalse(who.ok)
        self.assertEqual(who.reason, "too_short")

    def test_short_clips_get_a_gentler_threshold(self):
        class Fixed:  # always scores 0.45 against the voiceprint
            def embed(self, audio):
                return np.array([0.45, np.sqrt(1 - 0.45 ** 2)], np.float32)
        v = speakerid.Verifier(Fixed(), np.stack([ME]), 0.5, log_path=Path(tempfile.mkdtemp()) / "s.csv")
        self.assertTrue(v.check(speech(0.6, 0.2)).ok)  # "yes": 0.45 >= 0.5 - 0.08
        self.assertFalse(v.check(speech(2.0, 0.2)).ok)  # a whole sentence must reach 0.5

    def test_every_check_is_logged_for_tuning(self):
        v = verifier()
        v.check(speech(level=0.2), "follow-up")
        v.check(speech(level=0.05), "request")
        lines = v.log_path.read_text().splitlines()
        self.assertEqual(lines[0].split(",")[0:3], ["time", "where", "score"])
        self.assertIn(",follow-up,", lines[1])
        self.assertTrue(lines[1].split(",")[5] == "1" and lines[2].split(",")[5] == "0")

    def test_threshold_is_chosen_from_your_own_scores_inside_safe_limits(self):
        close = np.stack([np.array([1, 0.1], np.float32) / np.linalg.norm([1, 0.1])] * 4)
        self.assertEqual(speakerid.choose_threshold(close), 0.55)  # very consistent voice: capped
        spread = np.stack([np.array([np.cos(a), np.sin(a)], np.float32) for a in (0.0, 1.5, 3.0, 4.5)])
        self.assertEqual(speakerid.choose_threshold(spread), 0.40)  # noisy enrolment: never below 0.40
        self.assertEqual(speakerid.choose_threshold(spread[:2]), 0.45)

    def test_voiceprint_round_trip(self):
        path = Path(tempfile.mkdtemp()) / "vp.npz"
        speakerid.save_voiceprint(np.stack([ME, OTHER]), path, threshold=0.47)
        emb, thr = speakerid.load_voiceprint(path)
        self.assertEqual(emb.shape, (2, 2))
        self.assertAlmostEqual(thr, 0.47, places=5)
        self.assertIsNone(speakerid.load_voiceprint(Path(tempfile.mkdtemp()) / "none.npz"))

    def test_without_a_voiceprint_the_lock_is_off_and_says_so(self):
        speakerid.reset_for_tests()
        said = []
        with mock.patch.object(config, "SPEAKER_PRINT", Path(tempfile.mkdtemp()) / "none.npz"):
            self.assertIsNone(speakerid.current(said.append))
        self.assertIn("-Mode enrol", said[0])
        speakerid.reset_for_tests()

    def test_can_be_turned_off(self):
        speakerid.reset_for_tests()
        with mock.patch.object(config, "SPEAKER_VERIFY", False):
            self.assertIsNone(speakerid.current(lambda m: self.fail("must stay silent")))
        speakerid.reset_for_tests()


class LoopTests(unittest.TestCase):
    """The same wake loop as test_followup_overlap, with a verifier that says who is talking, recording by recording."""

    def tearDown(self):
        speakerid.reset_for_tests()

    def run_loop(self, takes, followup_seconds=8.0):
        """takes: list of (text Whisper would write, level of the voice). Returns (what reached the brain, printed text, whisper calls)."""
        events, takes, texts = [], list(takes), []
        heard_by_whisper = []

        class Listener:
            def wait_for_wake_word(self):
                if not takes:
                    raise KeyboardInterrupt

            def record_request(self, prefix=(), backchannel=None, no_speech_timeout=None):
                if not takes:
                    return np.zeros(0, dtype=np.float32)  # the follow-up window ran out of silence
                text, level = takes.pop(0)  # one recording per take, whether or not Whisper ever hears it
                texts.append(text)
                return speech(1.5, level)

        class Stt:
            device = "cpu"

            def transcribe(self, audio):
                heard_by_whisper.append(1)
                return texts.pop(0)

        def fake_reply(brain, text, *a, **k):
            events.append(text)
            return "Answer."

        out = io.StringIO()
        speakerid.install(verifier())
        with mock.patch.dict(sys.modules, {"jarvis.wake": types.SimpleNamespace(WakeListener=Listener),
                                           "jarvis.stt": types.SimpleNamespace(Transcriber=Stt)}), \
                mock.patch.object(main, "reply", side_effect=fake_reply), \
                mock.patch.object(config, "FOLLOWUP_SECONDS", followup_seconds), \
                mock.patch.object(config, "FOLLOWUP_SETTLE", 0), \
                mock.patch.object(config, "SPEAK_COOLDOWN", 0), \
                contextlib.redirect_stdout(out):
            main.wake_loop(types.SimpleNamespace(), types.SimpleNamespace(cues=None))
        return events, out.getvalue(), heard_by_whisper

    def test_a_voice_that_is_not_you_after_the_wake_word_is_never_transcribed(self):
        events, printed, whisper = self.run_loop([("what a plot twist", 0.05)])
        self.assertEqual(events, [])
        self.assertEqual(whisper, [])  # dropped before Whisper: no GPU time spent on the TV
        self.assertIn("ignored: not your voice", printed)

    def test_you_are_answered_and_the_tv_in_the_follow_up_window_is_not(self):
        events, printed, whisper = self.run_loop([("what time is it", 0.2), ("the contestant won", 0.05)])
        self.assertEqual(events, ["what time is it"])
        self.assertEqual(len(whisper), 1)
        self.assertIn("ignored: not your voice", printed)  # the TV got no answer

    def test_you_in_the_follow_up_window_are_answered_without_the_wake_word(self):
        events, _, _ = self.run_loop([("what time is it", 0.2), ("and tomorrow", 0.2)])
        self.assertEqual(events, ["what time is it", "and tomorrow"])


class ConfirmTests(unittest.TestCase):
    def tearDown(self):
        speakerid.reset_for_tests()

    def ask(self, level):
        stt = mock.Mock()
        stt.transcribe.return_value = "yes"
        speakerid.install(verifier())
        with contextlib.redirect_stdout(io.StringIO()):
            return main.voice_confirmer(lambda *a: speech(1.0, level), stt, None)("Open notepad?"), stt

    def test_your_yes_counts(self):
        answer, _ = self.ask(0.2)
        self.assertTrue(answer)

    def test_a_tv_saying_yes_counts_as_no_and_whisper_is_not_even_asked(self):
        answer, stt = self.ask(0.05)
        self.assertFalse(answer)
        stt.transcribe.assert_not_called()

    def test_without_the_lock_it_works_as_before(self):
        speakerid.install(None)
        stt = mock.Mock()
        stt.transcribe.return_value = "yes"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(main.voice_confirmer(lambda *a: speech(1.0, 0.05), stt, None)("Open notepad?"))


class GateTests(unittest.TestCase):
    """StreamGate: the same lock in front of Gemini Live's continuous audio."""

    def setUp(self):
        self.t = 0.0
        self.said = []
        self.gate = speakerid.StreamGate(verifier(), clock=lambda: self.t, say=self.said.append)

    def block(self, level, seconds=0.128):
        self.t += seconds
        x = (np.random.default_rng(int(self.t * 1000)).standard_normal(int(seconds * 16000)) * level).clip(-1, 1)
        return (x * 32767).astype(np.int16).tobytes()

    def feed_voice(self, level, seconds):
        out = []
        for _ in range(int(seconds / 0.128)):
            out += self.gate.feed(self.block(level))
        return out

    def feed_quiet(self, seconds):
        out = []
        for _ in range(int(seconds / 0.128)):
            out += self.gate.feed(self.block(0.001))
        return out

    def test_quiet_room_passes_straight_through(self):
        self.assertEqual(len(self.feed_quiet(1.0)), 7)

    def test_your_voice_is_held_a_moment_then_released_in_full(self):
        out = self.feed_voice(0.2, 2.0)
        sent = np.frombuffer(b"".join(out), dtype=np.int16)
        self.assertEqual(len(out), 15)  # nothing lost: 15 blocks in, 15 out
        self.assertGreater(np.abs(sent).max(), 1000)
        self.assertEqual(self.gate.accepted, 1)

    def test_another_voice_is_replaced_by_silence_of_the_same_length(self):
        out = self.feed_voice(0.05, 3.2)  # a no is only final after 3 s of speech
        self.assertEqual(len(out), 25)
        self.assertEqual(np.abs(np.frombuffer(b"".join(out), dtype=np.int16)).max(), 0)
        self.assertEqual(self.gate.rejected, 1)
        self.assertIn("not your voice", self.said[0])

    def test_the_next_utterance_is_judged_on_its_own(self):
        self.feed_voice(0.05, 1.5)
        self.feed_quiet(1.2)  # a pause ends the utterance
        out = self.feed_voice(0.2, 1.5)
        self.assertGreater(np.abs(np.frombuffer(b"".join(out), dtype=np.int16)).max(), 1000)

    def test_a_short_word_is_judged_when_it_ends(self):
        out = self.feed_voice(0.2, 0.5) + self.feed_quiet(1.2)
        self.assertGreater(np.abs(np.frombuffer(b"".join(out), dtype=np.int16)).max(), 1000)
        self.assertEqual(self.gate.accepted, 1)

    def test_a_gap_in_the_audio_starts_over(self):
        self.feed_voice(0.05, 1.5)
        self.t += 3.0  # he spoke, the mic was muted
        out = self.feed_voice(0.2, 1.5)
        self.assertGreater(np.abs(np.frombuffer(b"".join(out), dtype=np.int16)).max(), 1000)


class EnrolTests(unittest.TestCase):
    class Stream:
        """A fake mic stream: 1 s of room, then speech for 2 s, then quiet; repeats for every phrase."""
        def __init__(self, level):
            self.level, self.n = level, 0
            self.per_phrase = [0.001] * 32 + [self.level] * 63 + [0.001] * 40  # 32 ms frames

        def read(self, n):
            level = self.per_phrase[self.n % len(self.per_phrase)]
            self.n += 1
            rng = np.random.default_rng(self.n)
            return (rng.standard_normal(n) * level).astype(np.float32).reshape(-1, 1), False

    class Mic:
        def __init__(self, stream):
            self.stream = stream

        @contextlib.contextmanager
        def listen(self, dtype="float32"):
            yield self.stream

    def test_enrolment_records_every_phrase_and_saves_a_voiceprint(self):
        path = Path(tempfile.mkdtemp()) / "vp.npz"
        said = []
        with mock.patch.object(config, "SPEAKER_PRINT", path):
            emb, thr = enrol.enrol(self.Mic(self.Stream(0.2)), FakeEmbedder(), log=said.append, pause=lambda s: None, bar=lambda t: None)
        self.assertEqual(len(emb), len(enrol.PHRASES))
        self.assertTrue(path.exists())
        self.assertTrue(0.40 <= thr <= 0.55)
        self.assertTrue(any("Speak now" in line for line in said))

    def test_noise_is_measured_before_speak_now_is_printed(self):
        """The 1 s of room noise must be read BEFORE 'Speak now!', or the start of the first sentence is eaten."""
        stream = self.Stream(0.2)
        events = []
        real_read = stream.read
        stream.read = lambda n: (events.append("read"), real_read(n))[1]
        said = []

        def log(line):
            said.append(line)
            events.append("speak" if line.strip() == "Speak now!" else "log")

        with mock.patch.object(config, "SPEAKER_PRINT", Path(tempfile.mkdtemp()) / "vp.npz"):
            enrol.enrol(self.Mic(stream), FakeEmbedder(), log=log, pause=lambda s: None, phrases=["one"], bar=lambda t: None)
        reads_before = events[:events.index("speak")].count("read")
        self.assertGreaterEqual(reads_before, 31)  # 1 s = 31 frames of 32 ms measured first

    def test_enrolment_uses_the_same_auto_gain_as_live(self):
        quiet = self.Stream(0.004)
        gained = enrol.GainedStream(quiet)
        loud = max(np.abs(gained.read(512)[0]).max() for _ in range(40))
        self.assertGreater(loud, 0.004 * 3)  # a quiet mic is lifted (the room hiss is lifted too: same as live)
        self.assertIsInstance(gained.gain, __import__("jarvis.gain", fromlist=["AutoGain"]).AutoGain)

    def test_level_bar_shows_the_level(self):
        self.assertEqual(enrol.level_bar(0.0, width=10), "[----------]")
        self.assertEqual(enrol.level_bar(0.25, width=10), "[##########]")
        self.assertEqual(enrol.level_bar(9.0, width=10), "[##########]")

    def test_a_whisper_too_quiet_to_hear_is_retried_then_explained(self):
        class Silent(self.Stream):
            def __init__(self):
                super().__init__(0.0005)

        with mock.patch.object(config, "SPEAKER_PRINT", Path(tempfile.mkdtemp()) / "vp.npz"):
            with self.assertRaises(RuntimeError) as ctx:
                enrol.enrol(self.Mic(Silent()), FakeEmbedder(), log=lambda m: None, pause=lambda s: None, phrases=["one"], bar=lambda t: None)
        self.assertIn("Sound > Input", str(ctx.exception))


@unittest.skipUnless(config.SPEAKER_MODEL.exists(), "speaker model not downloaded (setup.ps1 does it)")
class RealModelTests(unittest.TestCase):
    def test_real_network_gives_a_unit_voiceprint_that_ignores_loudness(self):
        emb = speakerid.Embedder()
        t = np.arange(32000) / 16000
        voice = (np.sin(2 * np.pi * 140 * t) * (1 + np.sin(2 * np.pi * 3 * t)) * 0.3
                 + np.random.default_rng(0).standard_normal(32000) * 0.05).astype(np.float32)
        a, b = emb.embed(voice * 0.03), emb.embed(voice)
        self.assertEqual(a.shape, (256,))
        self.assertAlmostEqual(float(np.linalg.norm(a)), 1.0, places=4)
        self.assertGreater(float(a @ b), 0.99)  # a quiet mic does not change who you are


if __name__ == "__main__":
    unittest.main()
