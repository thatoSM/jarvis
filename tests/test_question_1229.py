"""29 December, 16:30, a game full screen: a question about the screen. The read met a busy Google, he said he could not read
it, and "trying another way" sent him to a browser with pc_steps, pulling the player out of the game."""
import unittest
from unittest import mock

import test_live_race as race
from jarvis import checkpoint, confirm, games, live, request, result as res, winfocus

ASKED = "What do you think about this matchup on the screen of Playing League of Legends?"
SAID = "I couldn't read the screen to see the champions. You'll need to tell me who is playing whom."
BUSY = "I couldn't read the screen because Gemini failed: 503 UNAVAILABLE."
STEPS = {"steps": ["in browser", "website matchup"], "target": "Google Chrome"}


class AQuestionNeverActs(race.Race):
    def turn(self, words):
        self.c.user_text = words
        self.c.request = req = request.Request(words)
        req.record("pc_read_screen", {"question": "matchup"}, res.failed(BUSY, "not_read"))
        req.record("pc_look", {}, res.ok("Looked.", "seen"))
        req.calls, self.c.job_started = 2, self.t
        return req

    def test_another_way_is_only_another_look(self):
        req = self.turn(ASKED)
        owed = self.s._try_another(self.c, SAID)
        self.assertEqual(owed[0], live._LOOK_AGAIN)
        self.assertEqual(owed[1], live.BUSY_EYES)
        ran = []
        self.s.tools = {"pc_steps": lambda **kw: ran.append(kw), "open_website": lambda **kw: ran.append(kw),
                        "pc_read_screen": lambda **kw: res.ok("Read it.", "seen")}
        for name, args in (("pc_steps", STEPS), ("open_website", {"url": "https://example.com"})):
            self.assertEqual(self.s._run_tool(name, args, req).status, res.REFUSED)
        self.assertEqual(ran, [])
        self.assertEqual(self.s._run_tool("pc_read_screen", {}, req).status, res.OK)

    def test_it_is_never_sent_on_to_act(self):
        self.assertFalse(live._not_done(self.turn(ASKED), ASKED))

    def test_a_job_still_gets_another_way(self):
        words = "Open the newest video on that channel."
        req = self.turn(words)
        self.assertEqual(self.s._try_another(self.c, "I could not open it.")[0], live._TRY)
        self.assertFalse(getattr(req, "look_only", False))

    def test_in_a_game_a_question_opens_nothing_even_the_first_time(self):
        req = self.turn(ASKED)
        ran = []
        self.s.tools = {"pc_steps": lambda **kw: ran.append(kw)}
        with mock.patch.object(games, "input_refusal", lambda: games.REFUSAL):
            self.assertEqual(self.s._run_tool("pc_steps", STEPS, req).reason, "game")
        self.assertEqual(ran, [])


class NoWindowSwapOverAGame(unittest.TestCase):
    def stays(self, words, title):
        with mock.patch.object(games, "input_refusal", lambda: games.REFUSAL), \
                mock.patch.object(confirm, "current", lambda: request.Request(words)):
            return winfocus._stays_behind(title)

    def test_only_a_window_you_asked_for_comes_forward(self):
        self.assertTrue(self.stays(ASKED, "New Tab - Google Chrome"))
        self.assertTrue(self.stays("", "Untitled - Notepad"))
        self.assertFalse(self.stays("Open Notepad.", "Untitled - Notepad"))
        self.assertFalse(self.stays("Switch to Discord.", "#general - Discord"))


class QuestionOrJob(unittest.TestCase):
    def test_told_apart(self):
        for words in (ASKED, "Who is winning?", "What time is it?", "How do I open the settings?", "Do you think I will win?"):
            self.assertTrue(checkpoint.is_question(words), words)
        for words in ("Open Notepad.", "Can you close that tab?", "Click the right answer on the screen.",
                      "What is this? Then close it.", "Find me the Wikipedia page about the Vaal River.",
                      "No, I wanted you to open their main channel.", "Would you put on the newest video?"):
            self.assertFalse(checkpoint.is_question(words), words)


for name in [n for n in dir(race.Race) if n.startswith("test_")]:
    setattr(AQuestionNeverActs, name, None)  # those run in their own file
del race

if __name__ == "__main__":
    unittest.main()
