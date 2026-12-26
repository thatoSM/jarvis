"""The line never closes while you are speaking, and the log says whether you were heard before it closed."""
import unittest
from types import SimpleNamespace as NS

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import live


class Closing(unittest.TestCase):
    def convo(self, voice=float("-inf"), spoke=float("-inf"), locked=False):
        return NS(locked=locked, last_voice_at=voice, spoke_at=spoke, held_for_speech=None)

    def still(self, convo, now):
        return live.LiveSession._still_speaking(None, convo, now)

    def test_heard_a_moment_ago_holds_the_line(self):
        self.assertTrue(self.still(self.convo(voice=100.5), 101))
        self.assertTrue(self.still(self.convo(spoke=100.5), 101))  # a quiet mic: only the voice detector heard it
        self.assertFalse(self.still(self.convo(voice=100.5), 105))
        self.assertFalse(self.still(self.convo(), 101))

    def test_the_two_closes_of_25_december(self):
        # jarvis.log 13:48:44 and 13:50:19: the 30 s ran out 1.5 s and 2.2 s after a voice was last heard, and the line closed
        for quiet in (1.5, 2.2):
            self.assertTrue(self.still(self.convo(spoke=100.0), 100.0 + quiet), quiet)

    def test_a_tv_cannot_hold_it_for_ever(self):
        convo = self.convo(voice=100.0)
        self.assertTrue(self.still(convo, 100))
        convo.last_voice_at = 100 + live.SPEAKING_HOLD_MAX
        self.assertFalse(self.still(convo, 100 + live.SPEAKING_HOLD_MAX + 1))

    def test_your_own_voice_holds_it_however_long_you_talk(self):
        # jarvis.log 25 December 19:31:56 and 19:33:11: it closed 0.1 s and 0.0 s after speech was last heard
        convo = self.convo(spoke=100.0, locked=True)
        for second in range(120):
            convo.spoke_at = 100.0 + second
            self.assertTrue(self.still(convo, 100.0 + second), second)
        self.assertFalse(self.still(convo, convo.spoke_at + live.SPEAKING_GRACE + 1))

    def test_a_long_story_is_not_a_silent_line(self):
        # 19:33:58: he had talked for 15 s, Google writes nothing down until you stop, and the line was replaced under him
        s = live.LiveSession(connect=None, models=["m"], clock=lambda: 100.0)
        convo = live._Convo(lambda: 100.0)
        convo.phrase_at, convo.phrase_messages, convo.messages = 80.0, 3, 3
        player = NS(busy=lambda: False)
        self.assertFalse(s._unheard(convo, player, 100.0))
        convo.phrase_ended = 90.0
        self.assertTrue(s._unheard(convo, player, 100.0))

    def test_the_log_line(self):
        said = live.LiveSession._speech_before_close(None, NS(last_voice_at=float("-inf"), spoke_at=float("-inf")), 9.0)
        self.assertIn("[live] closing on silence: no speech heard on this line", said)
        said = live.LiveSession._speech_before_close(None, NS(last_voice_at=4.0, spoke_at=6.0), 9.0)
        self.assertIn("[live] closing on silence: speech last heard 3.0 s before", said)


if __name__ == "__main__":
    unittest.main()
