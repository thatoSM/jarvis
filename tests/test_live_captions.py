"""Live subtitles, all with fakes: no screen, mic, speakers or Whisper model.
(Named to sort after test_commands, which swaps in a fake Gemini library before jarvis.brain loads.)

What this proves: the caption logic (words, colours, lines, fade), the on/off switch, the partial-words thread, and
that the voice loop / speaker / tray feed it. What it cannot prove: how the window looks and behaves on your screen.
That is the "Live subtitles" section of TESTING.md."""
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

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "captions.db")
os.environ["GEMINI_API_KEY"] = "fake-key"
for name in ("sounddevice", "piper_tts"):
    try:
        __import__(name)
    except Exception:
        sys.modules[name] = types.ModuleType(name)
sys.modules["sounddevice"].__dict__.setdefault("play", None)
sys.modules["piper_tts"].__dict__.setdefault("PiperVoice", object)

from jarvis import captions, config, main, tts  # noqa: E402
from jarvis.captions import CaptionModel, Word, plain  # noqa: E402
from jarvis.voiceloop import State, VoiceLoop  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def model(clock=None, **kw):
    return CaptionModel(clock=clock or Clock(), fade_after=4.0, fade_seconds=0.6, max_lines=2, line_chars=30, low_conf=0.5, **kw)


class ModelTests(unittest.TestCase):
    def test_partial_then_final_replaces_the_text(self):
        m = model()
        m.heard([Word("what"), Word("time")], final=False)
        self.assertEqual(plain(m.view()), ["what time"])
        m.heard([Word("what"), Word("time"), Word("is"), Word("it")], final=True)
        self.assertEqual(plain(m.view()), ["what time is it"])

    def test_low_confidence_words_are_grey_and_the_rest_white(self):
        m = model()
        m.heard([Word("play", 0.95), Word("the", 0.9), Word("beetle", 0.31)])
        roles = [r for _, r in m.view().lines[0]]
        self.assertEqual(roles, ["heard", "heard", "low"])
        self.assertNotEqual(captions.COLORS["low"], captions.COLORS["heard"])

    def test_plain_text_without_probabilities_is_never_grey(self):
        m = model()
        m.heard(captions.words_from_text("hello there"))
        self.assertEqual({r for _, r in m.view().lines[0]}, {"heard"})

    def test_the_reply_has_its_own_colour_and_replaces_what_you_said(self):
        m = model()
        m.heard(captions.words_from_text("what time is it"))
        m.reply_sentence("It is three o'clock.", 2.0)
        view = m.view()
        self.assertEqual(plain(view), ["It is three o'clock."])
        self.assertEqual({r for line in view.lines for _, r in line}, {"reply"})
        self.assertNotEqual(captions.COLORS["reply"], captions.COLORS["heard"])

    def test_at_most_two_lines(self):
        m = model()
        m.heard(captions.words_from_text("one two three four five six seven eight nine ten eleven twelve thirteen fourteen"), final=False)
        view = m.view()
        self.assertEqual(len(view.lines), 2)
        self.assertTrue(plain(view)[-1].endswith("fourteen"))  # while you talk, the newest words stay visible
        self.assertTrue(all(len(line) <= 30 for line in plain(view)))

    def test_a_long_reply_shows_only_the_sentence_being_said(self):
        m = model()
        m.reply_sentence("This is the first sentence of a long answer.", 3)
        m.reply_sentence("Here is the second one.", 2)
        self.assertEqual(plain(m.view()), ["Here is the second one."])

    def test_short_sentences_of_one_reply_share_the_bar(self):
        m = model()
        m.reply_sentence("Yes.", 1)
        m.reply_sentence("It is on.", 1)
        self.assertEqual(plain(m.view()), ["Yes. It is on."])

    def test_a_single_huge_sentence_is_cut_with_an_ellipsis(self):
        m = model()
        m.reply_sentence(" ".join(["word"] * 40), 5)
        view = m.view()
        self.assertEqual(len(view.lines), 2)
        self.assertEqual(plain(view)[-1][-1], "\u2026")

    def test_fades_four_seconds_after_the_last_words(self):
        clock = Clock()
        m = model(clock)
        m.heard(captions.words_from_text("hello"))
        clock.t += 3.9
        self.assertEqual(m.view().alpha, 1.0)
        clock.t += 0.4  # 4.3 s: fading
        self.assertTrue(0.0 < m.view().alpha < 1.0)
        clock.t += 1.0
        self.assertEqual(m.view().lines, [])
        self.assertEqual(m.view().alpha, 0.0)

    def test_the_fade_waits_until_the_sentence_has_been_spoken(self):
        clock = Clock()
        m = model(clock)
        m.reply_sentence("A long sentence that takes a while to say.", 6.0)  # 6 s of audio
        clock.t += 9.0  # still inside 6 s + 4 s
        self.assertEqual(m.view().alpha, 1.0)
        clock.t += 1.7
        self.assertEqual(m.view().alpha, 0.0)

    def test_new_words_bring_the_bar_back(self):
        clock = Clock()
        m = model(clock)
        m.heard(captions.words_from_text("first"))
        clock.t += 10
        self.assertEqual(m.view().alpha, 0.0)
        m.heard(captions.words_from_text("second"))
        self.assertEqual(plain(m.view()), ["second"])

    def test_empty_input_changes_nothing(self):
        m = model()
        m.heard([])
        m.reply_sentence("   ")
        self.assertEqual(m.view().lines, [])

    def test_words_from_whisper_pairs_drops_blanks_and_strips_spaces(self):
        words = captions.words_from_pairs([(" Hello", 0.9), (" ", 0.5), (" world", 0.2)])
        self.assertEqual([(w.text, w.prob) for w in words], [("Hello", 0.9), ("world", 0.2)])


class SwitchTests(unittest.TestCase):
    def setUp(self):
        self.path = pathlib.Path(tempfile.mkdtemp()) / "data" / "captions.json"

    def test_env_default_when_there_is_no_file(self):
        self.assertTrue(captions.is_enabled(self.path, default=True))
        self.assertFalse(captions.is_enabled(self.path, default=False))

    def test_the_tray_choice_wins_over_env(self):
        captions.set_enabled(False, self.path)
        self.assertFalse(captions.is_enabled(self.path, default=True))
        captions.set_enabled(True, self.path)
        self.assertTrue(captions.is_enabled(self.path, default=False))

    def test_toggle_flips_and_returns_the_new_state(self):
        self.assertFalse(captions.toggle(self.path, default=True))
        self.assertTrue(captions.toggle(self.path, default=True))

    def test_a_broken_file_falls_back_to_env(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("not json")
        self.assertTrue(captions.is_enabled(self.path, default=True))

    def test_hub_ignores_everything_while_switched_off(self):
        hub = captions.Captions(model(), enabled=lambda: False)
        hub.heard("hello")
        hub.reply_sentence("hi", 1)
        self.assertEqual(hub.model.view().lines, [])


class WindowTests(unittest.TestCase):
    def test_click_through_flags(self):
        style = captions.click_through_style(0x100)
        for flag in (captions.WS_EX_LAYERED, captions.WS_EX_TRANSPARENT, captions.WS_EX_TOOLWINDOW, captions.WS_EX_NOACTIVATE):
            self.assertTrue(style & flag)
        self.assertTrue(style & 0x100)  # the style it already had is kept
        self.assertEqual(captions.WS_EX_TRANSPARENT, 0x20)  # the documented Win32 value

    def test_no_screen_means_no_bar_and_no_crash(self):
        said = []
        bar = captions.CaptionBar(model(), log=said.append)
        fake_tk = types.SimpleNamespace(Tk=mock.Mock(side_effect=RuntimeError("no display")))
        with mock.patch.dict(sys.modules, {"tkinter": fake_tk}):
            self.assertFalse(bar.start(timeout=2))
        self.assertIn("Captions off", said[0])

    def test_start_returns_none_when_the_bar_cannot_open(self):
        said = []
        with mock.patch.object(captions.CaptionBar, "start", return_value=False), \
                mock.patch.object(captions.look, "open_bar", return_value=None):  # on Windows the new bar would open
            self.assertIsNone(captions.start(log=said.append))


class PartialTests(unittest.TestCase):
    class Mic:
        """Plays a script of 32 ms frames: `loud` frames of speech-level sound after `quiet` frames of silence."""

        def __init__(self, quiet, loud, level=0.01):
            self.script = [0.0] * quiet + [level] * loud
            self.listeners = 0

        def listen(self):
            outer = self

            class Stream:
                def __enter__(self_):
                    outer.listeners += 1
                    return self_

                def __exit__(self_, *a):
                    outer.listeners -= 1

                def read(self_, n):
                    time.sleep(0.001)
                    level = outer.script.pop(0) if outer.script else 0.0
                    return np.full((n, 1), level, dtype=np.float32), False

            return Stream()

    def run_partials(self, mic, words_for, every=0.0, min_level=0.003, seconds=0.6):
        got, calls = [], []

        def transcribe(audio):
            calls.append(float(np.max(np.abs(audio))))
            return words_for(len(calls))

        p = captions.PartialCaptioner(mic, transcribe, got.append, every=every, min_level=min_level)
        p.start()
        time.sleep(seconds)
        p.stop()
        return p, got, calls

    def test_words_grow_while_you_talk(self):
        mic = self.Mic(quiet=3, loud=400)
        _, got, _ = self.run_partials(mic, lambda n: [Word(w) for w in ["what", "time", "is", "it"][:n]])
        self.assertGreaterEqual(len(got), 2)
        self.assertEqual([w.text for w in got[0]], ["what"])
        self.assertGreater(len(got[-1]), len(got[0]))

    def test_silence_is_never_transcribed(self):
        mic = self.Mic(quiet=400, loud=0)
        p, got, calls = self.run_partials(mic, lambda n: [Word("you")])
        self.assertEqual((calls, got), ([], []))  # no "you" or "thank you" made up from room noise

    def test_a_quiet_mic_is_lifted_before_the_tiny_model_hears_it(self):
        mic = self.Mic(quiet=0, loud=400, level=0.01)
        _, _, calls = self.run_partials(mic, lambda n: [Word("hi")])
        self.assertTrue(calls and all(0.1 < c <= 1.0 for c in calls), calls)  # peak was 0.01, now about 0.16 (x16 cap)

    def test_stop_ends_the_thread_and_releases_the_mic(self):
        mic = self.Mic(quiet=0, loud=10000)
        p, _, _ = self.run_partials(mic, lambda n: [Word("hi")])
        self.assertEqual(mic.listeners, 0)
        self.assertIsNone(p._thread)

    def test_a_result_that_arrives_after_stop_is_dropped(self):
        release, got = threading.Event(), []

        def slow(audio):
            release.wait(2)
            return [Word("late")]

        p = captions.PartialCaptioner(self.Mic(0, 10000), slow, got.append, every=0.0, min_level=0.003)
        p.start()
        time.sleep(0.2)
        threading.Timer(0.1, release.set).start()
        p.stop()  # waits for the unfinished transcription, then nothing is shown
        self.assertEqual(got, [])

    def test_a_crashing_transcriber_is_reported_not_raised(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.run_partials(self.Mic(0, 100), lambda n: 1 / 0, seconds=0.3)
        self.assertIn("live words stopped", out.getvalue())

    def test_normalise_caps_the_gain(self):
        quiet = np.full(100, 0.0001, dtype=np.float32)
        self.assertAlmostEqual(float(captions.normalise(quiet).max()), 0.0016, places=4)  # x16 at most
        self.assertEqual(float(captions.normalise(np.zeros(10, dtype=np.float32)).max()), 0.0)


class HubTests(unittest.TestCase):
    def test_hub_starts_and_stops_partials_and_shows_live_words(self):
        started, stopped = [], []

        class FakeMic:
            pass

        class FakePartialModel:
            def words(self, audio):
                return [Word("hi")]

        hub = captions.Captions(model(), enabled=lambda: True)
        hub.attach_mic(FakeMic(), partial_model=FakePartialModel())
        for _ in range(100):
            if hub.partials:
                break
            time.sleep(0.01)
        self.assertIsNotNone(hub.partials)
        hub.partials.start = lambda: started.append(1)
        hub.partials.stop = lambda wait=3.0: stopped.append(1)
        hub.listening()
        hub.stopped_listening()
        self.assertEqual((started, stopped), ([1], [1]))
        hub.partials.on_words([Word("live"), Word("words")])
        self.assertEqual(plain(hub.model.view()), ["live words"])

    def test_partials_can_be_switched_off_in_env(self):
        hub = captions.Captions(model())
        with mock.patch.object(config, "CAPTION_PARTIALS", False):
            hub.attach_mic(object())
        time.sleep(0.05)
        self.assertIsNone(hub.partials)

    def test_partial_model_failure_keeps_the_final_captions(self):
        said = []
        hub = captions.Captions(model())
        with mock.patch.object(captions, "PartialModel", side_effect=ImportError("no faster_whisper")):
            hub.attach_mic(object(), log=said.append)
            for _ in range(100):
                if said:
                    break
                time.sleep(0.01)
        self.assertIn("Live words off", said[0])
        hub.heard("still works")
        self.assertEqual(plain(hub.model.view()), ["still works"])


class VoiceLoopTests(unittest.TestCase):
    def run_one(self, heard="what time is it", words=None):
        events = []

        class Listener:
            woke = 0

            def wait_for_wake_word(self):
                Listener.woke += 1
                if Listener.woke > 1:
                    raise KeyboardInterrupt
                events.append("wake")

            def record_request(self, *a, **k):
                return np.ones(1600, dtype=np.float32)

        class Stt:
            def transcribe(self, audio):
                return heard

            def caption_words(self):
                return words

        class Hub:
            def listening(self):
                events.append("listening")

            def stopped_listening(self):
                events.append("stopped")

            def heard(self, text, words=None):
                events.append(("heard", text, words))

            def reply_begin(self):
                events.append("reply_begin")

        loop = VoiceLoop(types.SimpleNamespace(), None, Listener(), Stt(), lambda *a: None, say=lambda m: None,
                         sleep=lambda s: None, captions=Hub())
        with mock.patch.object(config, "FOLLOWUP_SECONDS", 0), contextlib.redirect_stdout(io.StringIO()):
            loop.run()
        return events

    def test_live_words_run_only_while_listening_and_final_words_are_shown(self):
        words = [Word("what"), Word("time", 0.2)]
        events = self.run_one(words=words)
        self.assertEqual(events, ["stopped", "wake", "listening", "stopped", ("heard", "what time is it", words),
                                  "stopped", "reply_begin", "stopped"])

    def test_the_loop_works_without_captions(self):
        loop = VoiceLoop(types.SimpleNamespace(), None, types.SimpleNamespace(), types.SimpleNamespace(), lambda *a: None)
        loop._enter(State.IDLE, "test")
        self.assertEqual(loop.state, State.IDLE)


class SpeakerTests(unittest.TestCase):
    def test_each_sentence_is_announced_when_it_starts_playing_with_its_length(self):
        class Sd:
            def play(self, audio, rate):
                pass

            def wait(self):
                pass

            def stop(self):
                pass

        voice = types.SimpleNamespace(synthesize=lambda s: [types.SimpleNamespace(
            audio_int16_array=np.zeros(22050, dtype=np.int16), sample_rate=22050)])
        seen = []
        with mock.patch.object(tts, "sd", Sd()):
            speaker = tts.Speaker(voice=voice)
            speaker.on_sentence_start = lambda s, sec: seen.append((s, sec))
            speaker.speak("One. Two.")
            speaker.wait()
        self.assertEqual(seen, [("One.", 1.0), ("Two.", 1.0)])

    def test_a_failing_caption_callback_never_stops_the_voice(self):
        class Sd:
            plays = 0

            def play(self, audio, rate):
                Sd.plays += 1

            def wait(self):
                pass

            def stop(self):
                pass

        voice = types.SimpleNamespace(synthesize=lambda s: [types.SimpleNamespace(
            audio_int16_array=np.zeros(100, dtype=np.int16), sample_rate=22050)])
        with mock.patch.object(tts, "sd", Sd()):
            speaker = tts.Speaker(voice=voice)
            speaker.on_sentence_start = lambda s, sec: 1 / 0
            speaker.speak("One. Two.")
            speaker.wait()
        self.assertEqual(Sd.plays, 2)


class WiringTests(unittest.TestCase):
    def test_text_mode_and_no_captions_flag_open_no_bar(self):
        self.assertIsNone(main.start_captions(None, ["--mute"]))
        self.assertIsNone(main.start_captions(None, ["--wake", "--no-captions"]))

    def test_wake_mode_opens_the_bar_and_hooks_the_speaker(self):
        speaker = types.SimpleNamespace(on_sentence_start=None)
        fake = object.__new__(captions.Captions)
        fake.reply_sentence = lambda *a: None
        with mock.patch.object(captions, "start", return_value=fake):
            self.assertIs(main.start_captions(speaker, ["--wake"]), fake)
        self.assertEqual(speaker.on_sentence_start, fake.reply_sentence)

    def test_conflicting_flags_are_rejected(self):
        with mock.patch.object(sys, "argv", ["jarvis", "--captions", "--no-captions"]):
            with self.assertRaises(SystemExit):
                main.main()

    def test_the_captions_flag_switches_them_on_for_good(self):
        path = pathlib.Path(tempfile.mkdtemp()) / "c.json"
        captions.set_enabled(False, path)
        with mock.patch.object(captions, "start", return_value=None), \
                mock.patch.object(captions, "settings_path", return_value=path):
            main.start_captions(None, ["--wake", "--captions"])
        self.assertTrue(captions.is_enabled(path, default=False))

    def test_tray_menu_checkbox_follows_the_switch(self):
        items = {}

        class Icon:
            def __init__(self, *a):
                self.menu = None

            def run(self):
                pass

        fake = types.SimpleNamespace(Icon=Icon, Menu=lambda *a: a,
                                     MenuItem=lambda t, a, checked=None: items.__setitem__(t, (a, checked)) or t)
        path = pathlib.Path(tempfile.mkdtemp()) / "c.json"
        hub = types.SimpleNamespace(toggle=lambda: captions.toggle(path, True), is_enabled=lambda: captions.is_enabled(path, True))
        from jarvis import autostart
        autostart.run_tray(mock.Mock(), pystray=fake, image_factory=lambda s="x": s, captions=hub)
        action, checked = items["Show captions"]
        self.assertTrue(checked(None))
        action(None)
        self.assertFalse(checked(None))


class SttWordsTests(unittest.TestCase):
    def test_word_probabilities_are_collected_only_when_asked(self):
        from jarvis import stt
        word = types.SimpleNamespace(word=" hello", probability=0.42)
        seg = types.SimpleNamespace(text=" hello", words=[word], avg_logprob=-0.2, no_speech_prob=0.01, compression_ratio=1.0)
        seen = {}

        class Model:
            def transcribe(self, audio, **kw):
                seen.update(kw)
                return [seg], types.SimpleNamespace(duration_after_vad=1.0)

        t = object.__new__(stt.Transcriber)
        t.model = Model()
        self.assertEqual(t.transcribe((np.ones(16000, dtype=np.float32) * 0.1)), "hello")
        self.assertFalse(seen["word_timestamps"])
        self.assertEqual(t.caption_words(), None)
        t.want_words = True
        t.transcribe((np.ones(16000, dtype=np.float32) * 0.1))
        self.assertTrue(seen["word_timestamps"])
        self.assertEqual([(w.text, w.prob) for w in t.caption_words()], [("hello", 0.42)])


if __name__ == "__main__":
    unittest.main()
