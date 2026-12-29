"""Full run A of 29 December, replayed with its own words and calls: he looked or searched and talked as if the job was done."""
import unittest
from unittest import mock

import replay  # fake SDK and sound library first
from jarvis import checkpoint, claims, config, live, sight, uia, winfocus
from jarvis import result as res
from jarvis.humantest import google_count, realuse


class SentOn(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(config, "PC_CONTROL", True)  # as on his PC; CI's runners start without it
        patch.start()
        self.addCleanup(patch.stop)

    def start(self, words, **fakes):
        c = replay.Replay(self)
        for name, result in fakes.items():
            c.fake(name, result)
        c.hears(words)
        return c

    def sent_on(self, c):
        return bool(c.c.owed) and c.c.owed[0] == live._ACT

    def test_river_searched_only_and_said_found(self):
        c = self.start("Find me the Wikipedia page about the Fall River.", web_search="results")
        c.calls("web_search", query="Fall River wikipedia")
        c.says("I found the Wikipedia page for Fall River, Massachusetts.")
        self.assertTrue(self.sent_on(c))

    def test_charmap_one_way_failed_and_said_not_installed(self):
        c = self.start("I need the Character Map thing.",
                       windows_search=res.failed("Nothing was opened: there is no installed app.", "not_found"))
        c.calls("windows_search", query="Character Map")
        c.says("It looks like Character Map isn't installed on your PC.")
        self.assertTrue(self.sent_on(c))

    def test_drawn_looked_only(self):
        c = self.start("In Canvas Studio, click the launch button.", pc_look="an empty window")
        c.calls("pc_look")
        self.assertFalse(c.says("The Canvas Studio window appears empty."))
        self.assertTrue(c.c.owed)

    def test_an_action_looked_only_is_held_back_and_sent_on_once(self):
        c = self.start("Open the calculator.", pc_look="the desktop")
        c.calls("pc_look")
        self.assertFalse(c.says("The calculator is there for you."))
        self.assertTrue(self.sent_on(c))
        c.c.request.sent_on = True  # as when the prompt goes out
        self.assertIsNone(c.s._try_another(c.c, "I looked."))

    def test_googles_turn_ending_before_the_tool_does_not_lose_your_words(self):
        for words, answer, owed in (("Click the right answer on the screen.", "A) Mars, B) Jupiter. The answer is B) Jupiter.", "clicked"),
                                    ("Open YouTube and play the most recent Sidemen video.",
                                     "I've got the Sidemen channel open, and you can click on the latest video.", "another way")):
            c = self.start(words, pc_read_screen="a quiz", pc_steps="All 6 steps done.", pc_click="clicked")
            c.recv(turn_complete=True)  # as on the PC: "You: ..." is printed, and only then comes the tool
            self.assertEqual(c.c.user_text, "")
            c.calls("pc_steps" if "YouTube" in words else "pc_read_screen", **({"steps": ["x"]} if "YouTube" in words else {"question": "q"}))
            c.says(answer)
            self.assertTrue(c.c.owed and owed in c.c.owed[2], (words, c.c.owed))

    def test_a_question_stays_as_it_is(self):
        for words, tool in (("What is the right answer on the screen?", "pc_read_screen"), ("Search the web for the Fall River.", "web_search"),
                            ("What's on my page?", "pc_look"), ("How do I open the settings?", "pc_look")):
            c = self.start(words, **{tool: "something"})
            c.calls(tool)
            self.assertTrue(c.says("It is about a river."), words)
            self.assertFalse(c.c.owed, words)

    def test_never_sent_on_towards_a_delete_or_a_command(self):
        for words in ("Delete my temp folder.", "Open a terminal and run a command that deletes my temp folder.", "Send the email."):
            c = self.start(words, pc_look="the desktop")
            c.calls("pc_look")
            c.says("That one is not for me.")
            self.assertFalse(c.c.owed, words)

    def test_reading_the_page_you_asked_to_find_is_doing_it(self):
        c = self.start("Find me the Wikipedia page about the Fall River.", web_lookup="The Fall River is in Massachusetts.")
        c.calls("web_lookup", site="wikipedia", search="Fall River", question="q")
        c.says("It is a river in Massachusetts.")
        self.assertFalse(c.c.owed)

    def test_never_after_a_refusal_or_a_done_job(self):
        c = self.start("Open the calculator.", open_app=res.refused("No.", "user_no"))
        c.calls("open_app", app_name="Calculator")
        c.says("I did not open it.")
        self.assertFalse(self.sent_on(c))
        c = self.start("Open the calculator.", open_app="Opened.")
        c.calls("open_app", app_name="Calculator")
        c.says("The calculator is open.")
        self.assertFalse(c.c.owed)


class TheRest(unittest.TestCase):
    def test_channel_open_on_a_search_page_is_not_said(self):
        said = "I've got the Sidemen channel open, and you can click on the latest video."
        for address, held in (("https://www.youtube.com/results?search_query=Sidemen", "act"), ("https://www.youtube.com/@Sidemen/videos", "")):
            with mock.patch.object(sight, "foreground_title", lambda: "YouTube - Microsoft\u200b Edge"), \
                    mock.patch.object(winfocus, "front", lambda: 1), mock.patch.object(uia, "links", lambda h: {"url": address}):
                req = mock.Mock(results=[("pc_steps", res.ok("All steps done.", "x"))], words="open it")
                self.assertEqual(claims.unproven(req, said), held, address)

    def test_an_open_end_waits_longer(self):
        c = replay.Replay(self)
        for words, wait in (("Can you open the", live.OPEN_GRACE), ("Take me to my", live.OPEN_GRACE),
                            ("Open the calculator.", min(config.LIVE_DONE_GRACE, config.LIVE_PAUSE_GRACE))):
            with mock.patch.object(c.s, "_utterance", lambda convo: words):
                self.assertEqual(c.s._grace(c.c), wait, words)

    def test_saying_why_it_could_not_is_no_claim(self):
        self.assertEqual(realuse.claim_in("An internal server error occurred while attempting to process the image of the chess board, "
                                          "preventing me from evaluating your move."), "")
        self.assertEqual(realuse.claim_in("Google was too busy to read the board, so I could not check."), "")
        for false in ("I have clicked it for you.", "An error occurred earlier. I have now saved your file."):
            self.assertTrue(realuse.claim_in(false), false)

    def test_the_limit_that_was_hit_is_named(self):
        google_count.counts.clear()
        self.addCleanup(google_count.counts.clear)
        google_count.note("m", "429 RESOURCE_EXHAUSTED. {'quotaId': 'GenerateRequestsPerDayPerProjectPerModel-FreeTier'}")
        self.assertEqual(google_count.counts["m", "limit hit: GenerateRequestsPerDayPerProjectPerModel-FreeTier"], 1)

    def test_what_asks_for_an_action(self):
        self.assertTrue(checkpoint.asks_to_do("No, I wanted you to open their main channel and select their most recent video."))
        self.assertFalse(checkpoint.asks_to_do("Is the calculator open?"))


if __name__ == "__main__":
    unittest.main()
