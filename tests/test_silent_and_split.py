"""Two faults from the realtest: silence after a screen read, and half of "On it." reaching you."""
import unittest
from unittest import mock

import test_commands  # noqa: F401  (installs the offline fakes)
import test_live

from jarvis import config, live, request
from jarvis import result as res
from jarvis.realtest import score

m, c = test_live.msg, test_live.content
RIGHT = "The answer is domain from -7 to -3, range from -15 to 0."
GOOD = "The domain is negative seven to negative three, and the range is negative fifteen to zero."
BAD = "The domain is negative seven to negative three, and the range is four to nine."
NEED = [-7.0, -3.0, -15.0, 0.0]


def pc_read_screen() -> str:
    """Read the screen."""
    request.bound().figures = (NEED, NEED, RIGHT)
    return res.ok("Question as read: q\nCheck: ok\nAnswer: domain from -7 to -3, range from -15 to 0", "read")


def pc_click() -> str:
    """Click."""
    return res.ok("Clicked 'Open'.", "the screen changed")


def heard(text):
    return m(server_content=c(input_transcription=test_live.said(text)))


def reply(text, byte=b"\7"):
    return m(server_content=c(model_turn=test_live.audio(byte * 100), output_transcription=test_live.said(text)))


def done():
    return m(server_content=c(turn_complete=True))


def calls(name):
    call = mock.Mock(id="1", args={})
    call.name = name
    return m(tool_call=mock.Mock(function_calls=[call]))


class Player(test_live.FakePlayer):
    def busy(self):
        return False


def run(*turns):
    """(audio played, lines the local voice said, lines printed as Jarvis, lines Gemini was asked to say)."""
    session = test_live.FakeSession(list(turns))
    asked = []
    send = session.send_realtime_input

    async def record(audio=None, text=None, **kw):
        if text:
            asked.append(text)
        else:
            await send(audio=audio, **kw)
    session.send_realtime_input = record
    s, _ = test_live.make(session, tools=[pc_read_screen, pc_click])
    player, spoken, printed = Player(), [], []
    s._player_factory, s.say_local = lambda: player, spoken.append
    with mock.patch.object(config, "FOLLOWUP_SECONDS", 0.2), mock.patch.object(config, "GEMINI_API_KEY", "fake"), \
            mock.patch.object(config, "SPEAK_COOLDOWN", 0.05), mock.patch.object(live, "RELAY_WAIT", 0.3), \
            mock.patch.object(live.memory, "save_message"):
        s.no_answer_seconds = 0.6  # longer than the follow-up window, as on the PC
        s.converse(None, say=lambda line: printed.append(line[8:]) if str(line).startswith("Jarvis: ") else None)
    return b"".join(player.audio), spoken, printed, asked


class SpeaksExactlyOnceAfterAScreenRead(unittest.TestCase):
    def solve(self, *after):
        return run([heard("solve the question on my screen"), done(), calls("pc_read_screen"), *after])

    def once(self, result, played_audio):
        played, spoken, printed, _ = result
        self.assertEqual((bool(played), spoken), (played_audio, [] if played_audio else [RIGHT]))
        self.assertEqual(len(printed), 1 if played_audio else 0)

    def test_no_reply_at_all(self):
        self.once(self.solve(), False)

    def test_an_empty_turn(self):
        self.once(self.solve(done()), False)

    def test_matching_numbers(self):
        self.once(self.solve(reply(GOOD), done()), True)

    def test_wrong_numbers(self):
        self.once(self.solve(reply(BAD), done()), False)

    def test_reply_split_over_several_messages(self):
        self.once(self.solve(reply("The domain is negative seven to negative three, "), 0.1,
                             reply("and the range is negative fifteen to zero."), done()), True)

    def test_reply_later_than_the_follow_up_window(self):
        self.once(self.solve(done(), 0.45, reply(GOOD), done()), True)

    def test_reply_with_no_turn_complete(self):
        self.once(self.solve(reply(GOOD)), True)


class NeverHalfOfOnIt(unittest.TestCase):
    def click(self, *turns):
        played, spoken, printed, _ = run(*turns)
        return played, printed

    def test_on_and_it_in_two_turns_with_an_empty_turn_between(self):
        played, printed = self.click([heard("click open"), reply("On", b"\1"), done(), done(), reply(" it.", b"\2"), done(),
                                      calls("pc_click"), reply("I clicked Open."), done()])
        self.assertFalse([p for p in printed if p.strip().lower().rstrip(".") in ("on", "it")], printed)
        self.assertEqual(played.count(b"\1") > 0, played.count(b"\2") > 0)

    def test_on_before_the_tool_call_and_it_after_it(self):
        played, printed = self.click([heard("click open"), reply("On", b"\1"), calls("pc_click"), reply(" it.", b"\2"), done(),
                                      reply("I clicked Open."), done()])
        self.assertFalse([p for p in printed if p.strip().lower().rstrip(".") in ("on", "it")], printed)
        self.assertEqual(played.count(b"\1") > 0, played.count(b"\2") > 0)

    def test_sound_before_its_words_is_played_whole(self):
        sound = m(server_content=c(model_turn=test_live.audio(b"\1" * 100)))
        played, printed = self.click([heard("click open"), sound, m(server_content=c(output_transcription=test_live.said("On"))),
                                      calls("pc_click"), reply(" it.", b"\2"), done(), reply("I clicked Open."), done()])
        self.assertIn(b"\2", played)

    def test_a_lone_it_is_never_said(self):
        played, printed = self.click([heard("click open"), calls("pc_click"), reply("it.", b"\2"), done(),
                                      reply("I clicked Open."), done()])
        self.assertNotIn(b"\2", played)
        self.assertEqual(printed, ["I clicked Open."])

    def test_a_sentence_that_starts_with_on_or_it_is_whole(self):
        for first, rest in (("On", " the page there is one button."), ("It", " is a button.")):
            played, printed = self.click([heard("what is this"), reply(first, b"\1"), reply(rest, b"\2"), done()])
            self.assertEqual(printed, [first + rest])
            self.assertTrue(b"\1" in played and b"\2" in played)


class ScoreIgnoresHalfAnAck(unittest.TestCase):
    def test_lone_it_is_not_an_answer(self):
        self.assertEqual(score.answers(["it.", "The Open button has been clicked."]), ["The Open button has been clicked."])

    def test_real_repeats_still_count(self):
        self.assertEqual(len(score.answers(["It is done.", "It is done now."])), 2)


if __name__ == "__main__":
    unittest.main()
