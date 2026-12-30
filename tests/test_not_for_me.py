"""30 December: a video woke him and he answered it for 90 seconds.

WHAT THIS PROVES: when the model says the words were not for him, nothing is said and the line closes, and your own words open it
again. It does NOT prove the model judges it rightly: that needs real Google."""
import unittest

import test_live_race as race


class NotForMe(race.Race):
    def control(self):
        return self.s._control(self.c, {"action": "not_for_me"}, lambda *_: None)

    def test_nothing_is_said_and_the_line_closes(self):
        self.hear("God, he's stupid.")
        self.control()
        self.gemini("Sounds like someone is testing you.", data=b"\0\0" * 2400, turn_complete=True)
        self.assertTrue(self.c.ending)
        self.assertEqual(self.p.written, [])

    def test_your_own_words_open_it_again(self):
        self.hear("God, he's stupid.")
        self.control()
        self.gemini(turn_complete=True)
        self.hear("What time is it in London?")
        self.assertEqual((self.c.ending, self.c.stray), (False, False))


for name in [n for n in dir(race.Race) if n.startswith("test_")]:
    setattr(NotForMe, name, None)  # those run in their own file
del race


if __name__ == "__main__":
    unittest.main()
