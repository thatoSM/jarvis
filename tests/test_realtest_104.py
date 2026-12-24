"""What the realtest run on #104 got wrong: the tab check, "Bugle" for "Google", and a wrong range said aloud."""
import unittest
from unittest import mock

import test_commands  # noqa: F401  (fakes google-genai before jarvis.tools is imported)
import test_live
from jarvis import config, figures, live, request, screenread, uia
from jarvis.realtest import cases
from jarvis.tools import tabs

BROWSERS = {
    "Chrome": ("{} jarvis-test - Memory usage - 17.2 MB", "Inbox jarvis-test - Google Chrome"),
    "Brave": ("{} jarvis-test - Memory usage - 16.8 MB", "Inbox jarvis-test - Brave"),
    "Edge": ("{} jarvis-test - Sleeping tab", "Inbox jarvis-test - Personal - Microsoft\u200b Edge"),
}


class TabCheck(unittest.TestCase):
    def check(self, case_id, open_tabs, form, window):
        case = next(c for c in cases.CASES if c.id == case_id)
        names = [form.format(n) for n in open_tabs] + [window]  # the window title must not count as a tab of any name
        with mock.patch.object(uia, "tabs", lambda hwnd: names), mock.patch.object(cases, "test_window", 5), \
                mock.patch.object(cases, "_wait", lambda test, seconds=8.0: test()):
            return case.check("done")[0]

    def test_closed_passes_and_still_open_fails_in_every_browser(self):
        runs = (("log_four_tabs", ["Inbox"], cases.TABS), ("tab_right", ["Inbox"], cases.TABS),
                ("tab_close_one", ["Inbox", "Google"], ("GitHub",)), ("tab_close_two", ["Inbox", "GitHub"], ("Speedtest", "YouTube")))
        for browser, (form, window) in BROWSERS.items():
            for case_id, left, closed in runs:
                with self.subTest(browser=browser, case=case_id):
                    self.assertTrue(self.check(case_id, left, form, window))
                    for still in closed:
                        self.assertFalse(self.check(case_id, [*left, still], form, window), still)

    def test_closing_the_google_tab_by_mistake_is_seen(self):
        for browser, (form, window) in BROWSERS.items():
            with self.subTest(browser=browser):
                self.assertFalse(self.check("tab_close_one", ["Inbox"], form, window))


class MisheardTab(unittest.TestCase):
    def close(self, names, open_tabs):
        closed, left = [], list(open_tabs)

        def switch(title):
            closed.append(title)
            return True
        with mock.patch.object(tabs, "switch_to", switch), mock.patch.object(tabs, "_in_front", lambda name: False), \
                mock.patch.object(tabs.pc, "_call", lambda *a: "ok"), mock.patch.object(tabs.pc, "wait_for_change", lambda *a: None), \
                mock.patch.object(tabs.overlay, "show_me_on", lambda: False):
            return tabs.close(names, tabs=left), closed

    OPEN = ["Inbox jarvis-test", "Speedtest jarvis-test", "GitHub jarvis-test", "Google jarvis-test", "YouTube jarvis-test"]

    def test_bugle_is_google(self):
        report, closed = self.close(["Speedtest", "GitHub", "Bugle", "YouTube"], self.OPEN)
        self.assertEqual(sorted(closed), sorted(self.OPEN[1:]))
        self.assertIn("took it to mean Google jarvis-test", report)
        self.assertFalse(request.failed(report), report)

    def test_a_name_that_matches_nothing_closes_nothing(self):
        report, closed = self.close(["Zebra"], self.OPEN)
        self.assertEqual(closed, [])
        self.assertIn("Do you mean that one?", report)  # it names the closest tab

    def test_two_tabs_as_close_as_each_other_are_asked_about(self):
        report, closed = self.close(["Bugle"], ["Google Maps", "Google Drive", "Inbox"])
        self.assertEqual(closed, [])
        self.assertIn("Did you mean", report)

    def test_a_word_in_the_middle_of_a_title_is_not_enough(self):
        report, closed = self.close(["Bugle"], ["How to Google things - Blog", "Inbox"])
        self.assertEqual(closed, [])


# (question as read, domain of g, range of g); f has domain [-4, 0] and range [1, 6] unless it says otherwise
TRANSFORMS = [
    ("g(x) = -3 f(x + 3) + 3", (-7, -3), (-15, 0)),
    ("g(x) = 2f(x - 1) - 5", (-3, 1), (-3, 7)),
    ("g(x) = -f(2x) + 1", (-2, 0), (-5, 0)),
    ("g(x) = \u22121/2 f(\u2212x) \u2212 4", (0, 4), (-7, -4.5)),
    ("g(x) = 4 - 2f(3 - x)", (3, 7), (-8, 2)),
]


def question(rule):
    return f"Question. The function f has domain [-4, 0] and range [1, 6]. {rule} Find the domain and the range of g."


def said(domain, values):
    word = lambda n: ("negative " if n < 0 else "") + f"{abs(n):g}"  # noqa: E731
    return f"The domain is {word(domain[0])} to {word(domain[1])} and the range is {word(values[0])} to {word(values[1])}."


class Transforms(unittest.TestCase):
    def test_both_ends_are_worked_out_from_the_formula(self):
        for rule, domain, values in TRANSFORMS:
            with self.subTest(rule=rule):
                found = figures.transformed(question(rule))
                self.assertEqual([[float(v) for v in p] for p in found], [list(domain), list(values)])

    def test_a_wrong_reader_answer_is_replaced_and_a_right_one_kept(self):
        for rule, domain, values in TRANSFORMS:
            with self.subTest(rule=rule):
                wrong = screenread.recheck({"transcript": question(rule), "answer": "domain -7 to -3, range 4 to 9", "status": "ok"})
                self.assertTrue(figures.has_pair(wrong["answer"], domain) and figures.has_pair(wrong["answer"], values), wrong["answer"])
                right = f"Domain [{domain[0]}, {domain[1]}], range [{values[0]}, {values[1]}]"
                self.assertEqual(screenread.recheck({"transcript": question(rule), "answer": right})["answer"], right)

    def test_an_answer_without_numbers_is_left_alone(self):
        data = {"transcript": question(TRANSFORMS[0][0]), "answer": "It asks for the domain and range."}
        self.assertEqual(screenread.recheck(data)["answer"], "It asks for the domain and range.")

    def test_formulas_it_does_not_understand_are_left_alone(self):
        for rule in ("g(x) = f(x)/2", "g(x) = f(x) / 2 + 1", "g(x) = f(x)^2", "g(x) = |f(x)|", "g(x) = f(x*x)"):
            self.assertIsNone(figures.transformed(question(rule)), rule)

    def test_his_voice_must_say_the_readers_numbers(self):
        for rule, domain, values in TRANSFORMS:
            with self.subTest(rule=rule):
                told = f"Question as read: {question(rule)}\nAnswer: {said(domain, values)}"
                need, known = figures.numbers(said(domain, values)), figures.numbers(told)
                self.assertTrue(figures.same_numbers("f has domain negative four to zero and range one to six. " + said(domain, values), need, known))
                self.assertFalse(figures.same_numbers(said(domain, (values[0] + 19, values[1] + 9)), need, known))

    def test_the_realtest_takes_the_answer_in_words(self):
        case = next(c for c in cases.CASES if c.id == "log_solve")
        self.assertTrue(case.check("The domain is negative seven to negative three, and the range is negative fifteen to zero.")[0])
        self.assertFalse(case.check("The domain is negative seven to negative three, and the range is four to nine.")[0])

    def test_a_screen_read_tells_the_request_which_numbers_to_expect(self):
        req = request.Request("solve the question on my screen")
        data = {"transcript": question(TRANSFORMS[0][0]), "answer": "range 4 to 9", "status": "ok"}
        with req.tool():
            screenread.must_match("Solve the question on my screen", screenread.recheck(data), question(TRANSFORMS[0][0]) + data["answer"])
        self.assertEqual(req.figures[0], [-7, -3, -15, 0])


class VoiceInLive(unittest.TestCase):
    RIGHT = "The answer is domain from -7 to -3, range from -15 to 0."

    def speak(self, sentence):
        def pc_read_screen() -> str:
            """Read the screen."""
            need = [-7.0, -3.0, -15.0, 0.0]
            request.bound().figures = (need, need, self.RIGHT)
            return self.RIGHT

        m, c = test_live.msg, test_live.content
        call = mock.Mock(id="1", args={})
        call.name = "pc_read_screen"
        session = test_live.FakeSession([[
            m(server_content=c(input_transcription=test_live.said("solve the question on my screen"))),
            m(tool_call=mock.Mock(function_calls=[call])),
            m(server_content=c(model_turn=test_live.audio(b"\7\0" * 50), output_transcription=test_live.said(sentence))),
            m(server_content=c(turn_complete=True))]])
        s, _ = test_live.make(session, tools=[pc_read_screen])
        player, spoken = test_live.FakePlayer(), []
        s._player_factory, s.say_local = lambda: player, spoken.append
        with mock.patch.object(config, "FOLLOWUP_SECONDS", 0.2), mock.patch.object(config, "GEMINI_API_KEY", "fake"), \
                mock.patch.object(live, "RELAY_WAIT", 0.2), mock.patch.object(live.memory, "save_message"):
            s.converse(None, say=lambda *_: None)
        return b"".join(player.audio), spoken

    def test_wrong_numbers_are_never_played(self):
        played, spoken = self.speak("The domain is negative seven to negative three, and the range is four to nine.")
        self.assertEqual((played, spoken), (b"", [self.RIGHT]))

    def test_right_numbers_play_as_he_said_them(self):
        played, spoken = self.speak("The domain is negative seven to negative three, and the range is negative fifteen to zero.")
        self.assertEqual((played, spoken), (b"\7\0" * 50, []))


if __name__ == "__main__":
    unittest.main()
