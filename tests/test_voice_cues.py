"""Kokoro voice + wake chime + thinking sound, all with fakes: no torch, model download, sound card or mic.
(Named to sort after test_commands, which swaps in a fake Gemini library before jarvis.brain loads.)"""
import os
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "cues.db")
os.environ["JARVIS_LATENCY_LOG"] = os.path.join(tempfile.mkdtemp(), "latency.log")
os.environ["GEMINI_API_KEY"] = "fake-key"

for name in ("sounddevice",):  # PortAudio may be missing on a test machine
    try:
        __import__(name)
    except Exception:
        sys.modules[name] = types.ModuleType(name)
sys.modules["sounddevice"].__dict__.setdefault("play", None)

from jarvis import config, confirm, doctor, latency, main, memory, sounds, tts, voices  # noqa: E402


def wait_for(cond, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


class FakeTensor:
    """Looks like the torch tensor Kokoro returns (.detach().cpu().numpy())."""
    def __init__(self, a):
        self.a = np.asarray(a, dtype=np.float32)

    def detach(self):
        return self

    def cpu(self):
        return self

    def numpy(self):
        return self.a


class FakePipeline:
    def __init__(self, parts):
        self.parts, self.calls = parts, []

    def __call__(self, text, voice, speed):
        self.calls.append((text, voice, speed))
        for p in self.parts:
            yield "g", "p", p


class KokoroVoiceTests(unittest.TestCase):
    def test_converts_tensors_to_int16_at_24khz_and_clips(self):
        pipe = FakePipeline([FakeTensor([0.0, 0.5, -0.5, 2.0, -3.0]), None])  # None = a chunk with no audio
        chunks = list(voices.KokoroVoice(voice="bm_lewis", speed=1.1, pipeline=pipe).synthesize("Hello."))
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].sample_rate, 24000)
        self.assertEqual(chunks[0].audio_int16_array.dtype, np.int16)
        self.assertEqual(list(chunks[0].audio_int16_array), [0, 16383, -16383, 32767, -32767])
        self.assertEqual(pipe.calls, [("Hello.", "bm_lewis", 1.1)])

    def test_kokoro_voice_is_a_british_male_one_but_piper_is_the_default_engine(self):
        self.assertTrue(config.KOKORO_VOICE.startswith("bm_"))
        self.assertEqual(config.TTS_ENGINE, "piper")  # Kokoro sounded more robotic on the PC: opt-in only

    def test_quiet_startup_warnings_hides_the_known_noise_only(self):
        import warnings
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always")
            voices.quiet_startup_warnings()  # adds "ignore" filters in front of the "always" one
            warnings.warn("Warning: You are sending unauthenticated requests to the HF Hub. Set HF_TOKEN", UserWarning)
            warnings.warn("dropout option adds dropout after all but last recurrent layer", UserWarning)
            warnings.warn("torch.nn.utils.weight_norm is deprecated", FutureWarning)
            warnings.warn("`torch.jit.script` is deprecated", DeprecationWarning)
            warnings.warn("something else you should see", UserWarning)
        self.assertEqual([str(w.message) for w in seen], ["something else you should see"])


class BuildVoiceTests(unittest.TestCase):
    def build(self, engine, kokoro, piper="piper-voice"):
        logs = []
        calls = []
        result = voices.build_voice(engine, log=logs.append,
                                    kokoro_factory=lambda: calls.append("k") or kokoro(),
                                    piper_factory=lambda: calls.append("p") or piper)
        return result, logs, calls

    def test_piper_is_the_default_engine_and_kokoro_is_opt_in(self):
        (voice, name), logs, calls = self.build(None, lambda: self.fail("kokoro must not load by default"))
        self.assertEqual((voice, name, calls, logs), ("piper-voice", "piper", ["p"], []))
        with mock.patch.object(config, "TTS_ENGINE", "kokoro"):
            (voice, name), logs, calls = self.build(None, lambda: "kokoro-voice")
        self.assertEqual((voice, name, calls), ("kokoro-voice", "kokoro", ["k"]))

    def test_any_kokoro_problem_falls_back_to_piper_with_a_clear_warning(self):
        def broken():
            raise ImportError("No module named 'kokoro'")
        (voice, name), logs, calls = self.build("kokoro", broken)
        self.assertEqual((voice, name, calls), ("piper-voice", "piper", ["k", "p"]))
        self.assertIn("WARNING", logs[0])
        self.assertIn("Piper", logs[0])
        self.assertIn("No module named 'kokoro'", logs[0])

    def test_piper_engine_never_touches_kokoro(self):
        (voice, name), logs, calls = self.build("piper", lambda: self.fail("kokoro must not load"))
        self.assertEqual((name, calls), ("piper", ["p"]))

    def test_unknown_engine_warns_and_uses_piper(self):
        (voice, name), logs, calls = self.build("elevenlabs", lambda: self.fail("no kokoro"))
        self.assertEqual(name, "piper")
        self.assertIn("elevenlabs", logs[0])

    def test_if_both_fail_the_error_surfaces_so_main_can_say_voice_disabled(self):
        def piper():
            raise FileNotFoundError("Voice not found")
        with self.assertRaises(FileNotFoundError):
            voices.build_voice("kokoro", log=lambda m: None, kokoro_factory=lambda: 1 / 0, piper_factory=piper)


class FakeSd:
    def __init__(self):
        self.played, self.waits, self.streams = [], 0, []

    def play(self, audio, rate, **kw):
        self.played.append((len(audio), rate))

    def wait(self):
        self.waits += 1

    def stop(self):
        pass

    def OutputStream(self, **kw):
        stream = FakeStream(**kw)
        self.streams.append(stream)
        return stream


class FakeStream:
    def __init__(self, **kw):
        self.kw, self.started, self.closed = kw, False, False

    def start(self):
        self.started = True

    def stop(self):
        pass

    def close(self):
        self.closed = True


class KokoroSpeakerTests(unittest.TestCase):
    """The avatar's lip sync and barge-in both read Speaker.playback_rms(); it must follow Kokoro's 24 kHz audio."""

    def make(self, sd):
        pipe = FakePipeline([FakeTensor(np.full(2400, 0.25))])  # 0.1 s at 24 kHz
        return tts.Speaker(voice=voices.KokoroVoice(pipeline=pipe), engine="kokoro")

    def test_plays_at_24khz_and_playback_rms_works(self):
        sd = FakeSd()
        with mock.patch.object(tts, "sd", sd):
            speaker = self.make(sd)
            self.assertEqual(speaker.engine, "kokoro")
            speaker.speak("Good evening, sir. Shall we begin?")  # two sentences = two synth calls
            speaker.wait()
            self.assertEqual(sd.played, [(2400, 24000)] * 2)
            self.assertIsNotNone(speaker.first_audio_time())

    def test_playback_rms_reads_the_current_sound(self):
        speaker = tts.Speaker(voice=object(), engine="kokoro")
        self.assertEqual(speaker.playback_rms(), 0.0)
        audio = (np.full(24000, 0.25) * 32767).astype(np.int16)
        speaker._playing = (audio, 24000, time.perf_counter())
        self.assertAlmostEqual(speaker.playback_rms(), 0.25, places=2)

    def test_first_word_stops_the_thinking_hum_and_interrupt_does_too(self):
        sd = FakeSd()
        cues = mock.Mock()
        with mock.patch.object(tts, "sd", sd):
            speaker = self.make(sd)
            speaker.cues = cues
            speaker.speak("Hello.")
            speaker.wait()
            cues.stop_thinking.assert_called()
            cues.reset_mock()
            speaker.interrupt()
            cues.stop_thinking.assert_called_once()


class SoundTests(unittest.TestCase):
    def test_chime_is_short_quiet_and_clean(self):
        chime = sounds.make_chime()
        self.assertEqual(chime.dtype, np.float32)
        self.assertTrue(0.2 < len(chime) / sounds.RATE < 0.4)
        self.assertLessEqual(float(np.abs(chime).max()), 0.31)
        self.assertEqual(float(chime[0]), 0.0)  # starts at zero: no click

    def test_thinking_loop_is_soft_and_loops_without_a_seam(self):
        loop = sounds.make_thinking_loop()
        self.assertLessEqual(float(np.abs(loop).max()), 0.1)
        self.assertAlmostEqual(float(loop[0]), 0.0, places=4)
        self.assertAlmostEqual(float(loop[-1]), 0.0, places=3)

    def test_loop_fades_in_and_out_instead_of_cutting(self):
        loop = sounds._Loop(np.ones(1000, dtype=np.float32), 24000)
        first = loop.fill(100)
        self.assertLess(first[0], 0.01)  # starts silent
        self.assertTrue(np.all(np.diff(first) >= 0))  # and rises smoothly
        loop.fill(int(sounds.FADE_SECONDS * 24000) + 10)
        self.assertEqual(loop.gain, 1.0)
        loop.target = 0.0
        down = loop.fill(int(sounds.FADE_SECONDS * 24000) + 10)
        self.assertTrue(np.all(np.diff(down) <= 1e-9))
        self.assertTrue(loop.silent)

    def test_chime_waits_for_the_sound_to_end(self):
        sd = FakeSd()
        cues = sounds.Cues(sd=sd, chime=True, thinking=True)
        cues.chime()
        self.assertEqual((len(sd.played), sd.waits), (1, 1))  # wait() = the mic is not opened while it still sounds

    def test_toggles_turn_each_sound_off(self):
        sd = FakeSd()
        cues = sounds.Cues(sd=sd, chime=False, thinking=False)
        cues.chime()
        cues.start_thinking()
        self.assertEqual((sd.played, sd.streams), ([], []))

    def test_wake_chime_is_off_by_default_and_the_hum_on(self):
        # the wake chime was unwanted: off unless WAKE_CHIME=1 in .env (the tray colour shows "listening" instead)
        self.assertFalse(config.WAKE_CHIME)
        self.assertTrue(config.THINKING_SOUND)
        with mock.patch.dict(os.environ, {"WAKE_CHIME": "1", "X_ON": "yes"}):
            self.assertTrue(config._flag("WAKE_CHIME", False))
            self.assertTrue(config._flag("X_ON", False))
        with mock.patch.dict(os.environ, {"WAKE_CHIME": "0", "X_ON": "yes"}):
            self.assertFalse(config._flag("WAKE_CHIME", True))
            self.assertTrue(config._flag("X_ON", False))

    def test_thinking_starts_once_and_stops_cleanly_any_number_of_times(self):
        sd = FakeSd()
        cues = sounds.Cues(sd=sd, chime=True, thinking=True)
        cues.stop_thinking()  # nothing running: harmless
        cues.start_thinking()
        cues.start_thinking()
        self.assertEqual(len(sd.streams), 1)
        self.assertTrue(cues.thinking and sd.streams[0].started)
        cues.stop_thinking()
        cues.stop_thinking()
        self.assertFalse(cues.thinking)
        self.assertTrue(wait_for(lambda: sd.streams[0].closed))

    def test_a_broken_sound_card_never_raises(self):
        class Broken:
            def play(self, *a, **k):
                raise OSError("no device")

            def OutputStream(self, **k):
                raise OSError("no device")
        cues = sounds.Cues(sd=Broken(), chime=True, thinking=True)
        with mock.patch("builtins.print"):
            cues.chime()
            cues.start_thinking()
            cues.stop_thinking()


class FakeBrain:
    active = "gemini"

    def __init__(self, error=None):
        self.error = error

    def ask(self, text, on_sentence=None):
        if self.error:
            raise self.error
        return "Hello."


class FakeSpeaker:
    engine = "kokoro"

    def __init__(self, cues, first_audio=None):
        self.cues, self._first, self.spoken = cues, first_audio, []

    def speak(self, text):
        self.spoken.append(text)

    def speak_part(self, text):
        self.spoken.append(text)

    def wait(self):
        pass

    def first_speech_seconds(self):
        return 0.2

    def first_audio_time(self):
        return self._first


class ReplyTests(unittest.TestCase):
    def setUp(self):
        memory.clear_messages()
        confirm.set_confirmer(lambda q: True)

    def test_thinking_hum_stops_when_the_brain_errors(self):
        cues = mock.Mock()
        with contextlib_redirect():
            main.reply(FakeBrain(RuntimeError("quota")), "hi", FakeSpeaker(cues))
        cues.stop_thinking.assert_called()

    def test_wake_to_first_audio_and_voice_engine_are_logged(self):
        turn = latency.Turn()
        start = time.perf_counter()
        with contextlib_redirect():
            main.reply(FakeBrain(), "hi", FakeSpeaker(mock.Mock(), first_audio=start + 1.5), turn, wake_at=start)
        self.assertAlmostEqual(turn.steps["wake_to_first_audio"], 1.5, places=2)
        self.assertEqual(turn.tts, "kokoro")

    def test_no_wake_time_means_no_wake_step(self):
        turn = latency.Turn()
        with contextlib_redirect():
            main.reply(FakeBrain(), "hi", FakeSpeaker(None, first_audio=time.perf_counter()), turn)
        self.assertNotIn("wake_to_first_audio", turn.steps)


def contextlib_redirect():
    import contextlib
    import io
    return contextlib.redirect_stdout(io.StringIO())


class WakeLoopTests(unittest.TestCase):
    def test_order_is_wake_then_chime_then_mic_then_thinking_then_reply(self):
        events = []

        class Listener:
            def wait_for_wake_word(self):
                events.append("wake")

            def record_request(self, prefix=(), backchannel=None):
                events.append("record")
                return np.ones(1600, dtype=np.float32)

        class Stt:
            device = "cpu"

            def transcribe(self, audio):
                events.append("transcribe")
                return "what time is it"

        cues = mock.Mock()
        cues.chime_async.side_effect = lambda: events.append("chime")
        cues.start_thinking.side_effect = lambda: events.append("thinking")
        speaker = FakeSpeaker(cues, first_audio=time.perf_counter())
        wake_mod = types.SimpleNamespace(WakeListener=Listener)
        stt_mod = types.SimpleNamespace(Transcriber=Stt)
        with mock.patch.dict(sys.modules, {"jarvis.wake": wake_mod, "jarvis.stt": stt_mod}), \
                mock.patch.object(main, "reply", side_effect=lambda *a, **k: (events.append("reply"), (_ for _ in ()).throw(KeyboardInterrupt))[0]), \
                contextlib_redirect():
            # reply raising KeyboardInterrupt ends the endless loop after one round
            try:
                main.wake_loop(FakeBrain(), speaker)
            except KeyboardInterrupt:
                pass
        self.assertEqual(events, ["wake", "chime", "record", "thinking", "transcribe", "reply"])

    def test_nothing_heard_stops_the_hum(self):
        class Listener:
            n = 0

            def wait_for_wake_word(self):
                pass

            def record_request(self, prefix=(), backchannel=None):
                Listener.n += 1
                if Listener.n > 1:
                    raise KeyboardInterrupt
                return np.ones(1600, dtype=np.float32)

        class Stt:
            device = "cpu"

            def transcribe(self, audio):
                return ""

        cues = mock.Mock()
        with mock.patch.dict(sys.modules, {"jarvis.wake": types.SimpleNamespace(WakeListener=Listener),
                                           "jarvis.stt": types.SimpleNamespace(Transcriber=Stt)}), contextlib_redirect():
            main.wake_loop(FakeBrain(), FakeSpeaker(cues))
        cues.start_thinking.assert_called_once()
        cues.stop_thinking.assert_called()  # safe to call again: every state change makes sure the hum is off


class BargeDebugTests(unittest.TestCase):
    """BARGE_DEBUG=1 prints the numbers behind every frame so you can paste them."""

    def run_barge(self, debug):
        from jarvis import bargein
        logs = []
        frames = [np.full(512, 0.02, dtype=np.float32)] * 3
        speaker = mock.Mock(is_speaking=lambda: True, playback_rms=lambda: 0.1)

        class Stream:
            n = 0

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n):
                Stream.n += 1
                if Stream.n > len(frames):
                    barge._stop.set()
                    return frames[0].reshape(-1, 1), False
                return frames[Stream.n - 1].reshape(-1, 1), False

        barge = bargein.MicBarge(vad=mock.Mock(process=lambda f: 0.3), open_stream=Stream, debug=debug, log=logs.append, mode="voice")
        barge.vad.reset = lambda: None
        barge._watch(speaker)
        return logs

    def test_one_pasteable_line_per_frame_with_vad_level_echo_and_threshold(self):
        logs = self.run_barge(True)
        lines = [l for l in logs if l.startswith("[barge] vad=")]
        self.assertGreaterEqual(len(lines), 3)
        for key in ("vad=0.30/", "mic=0.0200", "echo=", "need=", "run=0/"):
            self.assertIn(key, lines[0])
        self.assertIn("LOUD/novoice", lines[0])  # tells you which of the two conditions failed

    def test_silent_when_debug_is_off(self):
        self.assertEqual(self.run_barge(False), [])

    def test_the_numbers_explain_a_miss(self):
        from jarvis import bargein
        det = bargein.BargeInDetector(vad_threshold=0.6, min_ms=250, echo_margin=1.5)
        for _ in range(10):  # he talks at 0.1, the mic hears an echo of 0.05, so coupling = 0.5
            det.feed(0.05, 0.9, 0.1)
        det.feed(0.06, 0.9, 0.1)  # you talk only slightly above the echo
        self.assertAlmostEqual(det.last["echo"], 0.05, places=3)
        self.assertAlmostEqual(det.last["need"], 0.075, places=3)  # 1.5 x echo: 0.06 is not enough
        self.assertEqual(det.last["run"], 0)
        self.assertIn("quiet/VOICE", bargein.debug_line(det.last, 0.6, det.min_frames))


class BargeDefaultTests(unittest.TestCase):
    def test_on_by_default(self):
        self.assertTrue(config.BARGE_IN_DEFAULT)  # it worked on the PC's speakers (PR #24), so it is on now
        self.assertTrue(main.barge_wanted(["--wake"]))
        self.assertFalse(main.barge_wanted(["--wake", "--no-barge-in"]))

    def test_env_can_turn_the_default_off(self):
        with mock.patch.object(config, "BARGE_IN_DEFAULT", False):
            self.assertFalse(main.barge_wanted(["--wake"]))
            self.assertTrue(main.barge_wanted(["--wake", "--barge-in"]))

    def test_flags_are_known_and_conflict_is_rejected(self):
        self.assertIn("--no-barge-in", main.KNOWN_FLAGS)
        with mock.patch.object(sys, "argv", ["jarvis", "--wake", "--barge-in", "--no-barge-in"]):
            with self.assertRaises(SystemExit) as cm:
                main.main()
        self.assertIn("Pick one", str(cm.exception))


class LatencyCompareTests(unittest.TestCase):
    def test_compare_groups_by_voice_engine(self):
        path = Path(tempfile.mkdtemp()) / "l.log"
        with mock.patch.object(latency, "LOG_PATH", path):
            self.assertIn("No latency log", latency.compare())
            for engine, wake in (("piper", 2.0), ("piper", 3.0), ("kokoro", 1.0)):
                turn = latency.Turn()
                turn.tts = engine
                turn.set("wake_to_first_audio", wake)
                turn.set("first_speech", 0.1)
                turn.save("x")
            out = latency.compare()
        rows = {l.split()[0] + " " + l.split()[1]: l.split() for l in out.splitlines()[2:]}
        self.assertEqual(float(rows["piper wake_to_first_audio"][3]), 2.5)  # median of 2.0 and 3.0
        self.assertEqual(float(rows["kokoro wake_to_first_audio"][3]), 1.0)
        self.assertIn("wake_to_first_audio", latency.summary(path))


class DoctorKokoroTests(unittest.TestCase):
    def test_piper_engine_skips_kokoro_checks(self):
        for engine in ("piper", config.TTS_ENGINE):  # and so does the default
            with mock.patch.object(config, "TTS_ENGINE", engine):
                self.assertEqual(list(doctor._kokoro()), [])

    def test_missing_package_warns_and_says_piper_is_used(self):
        with mock.patch.object(config, "TTS_ENGINE", "kokoro"), mock.patch.object(doctor.importlib.util, "find_spec", return_value=None):
            (level, what, fix), = doctor._kokoro()
        self.assertEqual(level, "WARN")
        self.assertIn("Piper", what)
        self.assertIn("requirements-kokoro.txt", fix)

    def test_missing_espeak_gives_the_winget_command_and_msi_link(self):
        with mock.patch.object(config, "TTS_ENGINE", "kokoro"), \
                mock.patch.object(doctor.importlib.util, "find_spec", return_value=object()), \
                mock.patch.object(doctor, "_espeak_installed", return_value=False), \
                mock.patch.object(doctor, "_kokoro_model_cached", return_value=False):
            found = list(doctor._kokoro())
        espeak = [f for f in found if "espeak-ng" in f[1]]
        self.assertEqual(len(espeak), 1)
        self.assertIn("winget install eSpeak-NG.eSpeak-NG", espeak[0][2])
        self.assertIn("github.com/espeak-ng/espeak-ng/releases", espeak[0][2])
        self.assertTrue(all(level == "WARN" for level, _, _ in found))  # never a FAIL: Piper covers it

    def test_model_load_error_is_a_warning_with_the_voice_name_hint(self):
        with mock.patch.object(config, "TTS_ENGINE", "kokoro"), \
                mock.patch.object(doctor.importlib.util, "find_spec", return_value=object()), \
                mock.patch.object(doctor, "_espeak_installed", return_value=True), \
                mock.patch.object(doctor, "_kokoro_model_cached", return_value=True), \
                mock.patch.object(voices, "KokoroVoice", side_effect=RuntimeError("bad voice")):
            (level, what, fix), = doctor._kokoro()
        self.assertEqual(level, "WARN")
        self.assertIn("bad voice", what)
        self.assertIn("KOKORO_VOICE", fix)

    def test_all_good_is_silent(self):
        with mock.patch.object(config, "TTS_ENGINE", "kokoro"), \
                mock.patch.object(doctor.importlib.util, "find_spec", return_value=object()), \
                mock.patch.object(doctor, "_espeak_installed", return_value=True), \
                mock.patch.object(doctor, "_kokoro_model_cached", return_value=True), \
                mock.patch.object(voices, "KokoroVoice", return_value=object()):
            self.assertEqual(list(doctor._kokoro()), [])

    def test_espeak_found_on_path(self):
        with mock.patch.object(doctor.shutil, "which", return_value="C:/x/espeak-ng.exe"):
            self.assertTrue(doctor._espeak_installed())


if __name__ == "__main__":
    unittest.main()
