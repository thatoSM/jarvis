"""Games: his answers are heard, only unasked speech is held, and a near miss makes Whisper listen for the name."""
import sys
import types
import unittest
from unittest import mock

import numpy as np

sys.modules.setdefault("sounddevice", types.ModuleType("sounddevice"))  # CI has no audio library

from jarvis import config, games, identity, localcmd, main, quiet, wake, wakelog
from test_quiet import Base


class Spoken:
    def __init__(self):
        self.lines = []

    def speak(self, text):
        self.lines.append(text)

    def wait(self):
        pass

    def is_speaking(self):
        return False


class SoundInGames(Base):
    def setUp(self):
        super().setUp()
        game = mock.patch.object(quiet, "in_game", return_value=True)
        game.start()
        self.addCleanup(game.stop)
        quiet._seen["at"] = float("-inf")

    def test_an_answer_is_heard(self):
        # 29 Dec 14:47:04 "Yes, Thato?" was played as silence
        sound = np.full(10, 1000, dtype=np.int16)
        self.assertFalse(quiet.muted())
        self.assertEqual(quiet.silence(sound).max(), 1000)

    def test_a_timer_you_set_is_heard(self):
        speaker = Spoken()
        main.timer_notifier(speaker)("Your tea timer is done.")
        self.assertEqual(speaker.lines, ["Your tea timer is done."])
        self.assertFalse(quiet.muted())

    def test_unasked_speech_is_held(self):
        speaker = Spoken()

        class Brain:
            def take_notice(self):
                return "I'm offline."
        main.announce_mode(Brain(), speaker)
        with mock.patch.object(main.os, "getenv", return_value=None), mock.patch("jarvis.selfcheck.daily", return_value="Disk is filling."):
            main.announce_selfcheck(speaker)
        self.assertEqual(speaker.lines, [])

    def test_games_have_their_own_switch(self):
        localcmd.try_local("quiet in calls off")
        self.assertTrue(quiet.hold_unasked())
        localcmd.try_local("quiet in games off")
        self.assertFalse(quiet.hold_unasked())
        with mock.patch.object(quiet, "in_call", return_value=True):
            self.assertIsNone(quiet.reason())
            localcmd.try_local("quiet in calls on")
            self.assertEqual(quiet.reason(), "you are in a call")
        self.assertFalse(quiet.hold_unasked())
        localcmd.try_local("auto quiet on")
        self.assertTrue(quiet.hold_unasked())

    def test_the_old_games_off_keeps_calls_quiet(self):
        quiet._save(auto=False)  # data/quiet.json after "Turn off quiet in games" at 16:02:43 on the old code
        self.assertFalse(quiet.hold_unasked())
        with mock.patch.object(quiet, "in_call", return_value=True):
            self.assertEqual(quiet.reason(), "you are in a call")
        localcmd.try_local("quiet in games on")
        self.assertTrue(quiet.quiet_in_calls())
        self.assertTrue(quiet.hold_unasked())

    def test_calls_and_quiet_hours_as_before(self):
        with mock.patch.object(quiet, "in_call", return_value=True):
            self.assertTrue(quiet.muted())
        quiet.set_dnd(True)
        self.assertTrue(quiet.muted())


class Stream:
    """A microphone in a noisy game: the voice detector hears "speech" the whole time, so no phrase ever pauses."""

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n):
        return np.full((n, 1), 0.05, dtype=np.float32), False


class NearMissInGames(unittest.TestCase):
    def listen(self, scores, heard, in_game=True, seconds=4.0):
        listener = wake.WakeListener.__new__(wake.WakeListener)
        listener.vad = mock.Mock(**{"process.return_value": 0.9})
        listener.wake = mock.Mock()
        listener.gain, listener.fixed_gain = None, None
        listener.last_score, listener.log = 0.0, lambda line: self.lines.append(line)
        scores, asked, self.lines = list(scores), [], []
        listener.model_score = lambda chunk: scores.pop(0) if scores else 0.0
        listener.transcribe = lambda audio: asked.append(len(audio) / 16000) or heard
        listener.mic = mock.Mock(**{"listen.return_value": Stream()})
        ticks = iter(range(10 ** 6))
        listener.clock = lambda: next(ticks) * 0.001
        frames = iter([0.0] * int(seconds / 0.032))
        with mock.patch.object(wake.time, "monotonic", lambda: next(frames, 100.0)), mock.patch.object(games, "running", return_value=in_game), \
                mock.patch.object(wakelog, "log_trigger"), mock.patch.object(identity, "test_running_elsewhere", return_value=False), \
                mock.patch.object(config, "WAKE_WORDS", True):
            woke = listener.wait_for_wake_word(timeout=seconds)
        return woke, asked

    def test_a_near_miss_wakes_him(self):
        woke, asked = self.listen([0.2, 0.37, 0.42], "Javis.")  # 29 Dec 14:48:48
        self.assertTrue(woke)
        self.assertEqual(len(asked), 1)
        self.assertLessEqual(asked[0], 2.1)  # only the last two seconds, so it stays cheap
        self.assertIn("near miss 0.42", self.lines[-1])

    def test_no_name_no_wake(self):
        woke, asked = self.listen([0.48], "push the left side")
        self.assertFalse(woke)
        self.assertEqual(len(asked), 1)

    def test_outside_a_game_nothing_changes(self):
        woke, asked = self.listen([0.48], "Javis.", in_game=False)
        self.assertFalse(woke)
        self.assertEqual(asked, [])

    def test_a_low_score_is_not_a_near_miss(self):
        self.assertEqual(self.listen([0.2, 0.3], "Javis.")[1], [])


if __name__ == "__main__":
    unittest.main()
