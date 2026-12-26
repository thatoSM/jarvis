"""You can talk over him: his voice is taken out, yours goes on, and he stops for your words only."""
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import numpy as np

import test_commands  # noqa: F401  (installs the offline fakes)
from test_live import content, said
from jarvis import echo, live

BLOCK = 2048


class Loud:
    def process(self, x):
        return float(np.abs(x).max() > 0.05)


def block(level):
    return np.full(BLOCK, level, np.int16)


class Hearing(unittest.TestCase):
    def test_nothing_while_you_are_quiet_and_the_block_itself_when_he_is_too(self):
        talk = echo.TalkOver(Loud(), canceller=lambda far, near: near)
        self.assertEqual([talk.feed(block(10), True) for _ in range(3)], [[]] * 3)
        self.assertIsNone(talk.feed(block(10), False))

    def test_your_first_word_is_whole_and_the_end_is_sent(self):
        talk = echo.TalkOver(Loud(), canceller=lambda far, near: near)
        for _ in range(6):
            talk.feed(block(10), True)
        self.assertEqual(len(talk.feed(block(9000), True)), echo.BEFORE + 1)
        self.assertIn(sum(len(talk.feed(block(10), True)) for _ in range(20)), (echo.AFTER, echo.AFTER + 1))

    def test_with_headphones_your_voice_is_left_as_it_is(self):
        sd = NS(query_devices=lambda kind: {"name": "Headphones (Realtek Audio)"})
        with mock.patch.dict(sys.modules, {"sounddevice": sd}), mock.patch.object(echo.config, "HEADSET", ""):
            talk = echo.talk_over(Loud())
        np.testing.assert_array_equal(talk.apm(block(0), block(9000)), block(9000))
        for name, setting, wears in (("Speakers (HyperX)", "", False), ("Speakers (HyperX)", "1", True), ("Headphones", "0", False)):
            sd = NS(query_devices=lambda kind: {"name": name})
            with mock.patch.dict(sys.modules, {"sounddevice": sd}), mock.patch.object(echo.config, "HEADSET", setting):
                self.assertEqual(echo.headphones(), wears, (name, setting))

    def test_what_he_plays_reaches_the_canceller_in_step(self):
        pairs = []
        talk = echo.TalkOver(Loud(), canceller=lambda far, near: pairs.append((far[0], near[0])) or near)
        talk.played(np.full(3072, 500, np.int16), 24000)  # 128 ms at his rate
        talk.feed(block(7), True)
        self.assertEqual(pairs, [(500, 7)] * 12)

    def test_the_real_canceller_takes_him_out(self):
        # its own Python: other tests put a stand-in for Google's packages in this one
        out = subprocess.run([sys.executable, "-c", REAL], capture_output=True, text=True, cwd=Path(__file__).resolve().parents[1])
        self.assertEqual(out.returncode, 0, out.stderr[-500:])
        self.assertLess(float(out.stdout), 0.1)


REAL = """
import numpy as np
from jarvis import echo
rng = np.random.default_rng(1)
syllables = np.repeat(rng.uniform(0.1, 1, 60), 3200)  # 12 s of something that comes and goes like speech
him = (np.convolve(rng.normal(0, 1, len(syllables)), np.ones(6) / 6, "same") * syllables * 6000).astype(np.int16)
mic = np.concatenate([np.zeros(1600), him * 0.2])[:len(him)].astype(np.int16)  # 100 ms later, quite loud
talk, left = echo.TalkOver(None), []
for at in range(0, len(him) - 2048, 2048):
    talk.played(him[at:at + 2048], 16000)
    left.append(np.abs(talk._cancel(mic[at:at + 2048]).astype(float)).mean())
print(np.mean(left[40:]) / np.abs(mic[2048 * 40:].astype(float)).mean())
"""


class Player:
    def __init__(self):
        self.on_sound, self.cleared, self.playing = "set", 0, True

    def busy(self):
        return self.playing

    def clear(self):
        self.cleared += 1
        self.playing = False

    def write(self, _pcm):
        pass


class HeStops(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.session = live.LiveSession(connect=None, models=["m"], clock=lambda: 100.0)
        self.convo, self.player, self.lines = live._Convo(lambda: 100.0), Player(), []
        self.convo.source = NS(echo="on")
        self.session._player, self.convo.over = self.player, True

    async def hear(self, words):
        await self.session._on_content(content(input_transcription=said(words)), self.player, self.convo, self.lines.append)

    async def test_your_words_stop_him(self):
        self.convo.model_text = "The weather tomorrow is sunny with a light wind."
        await self.hear("no wait, open the other one")
        self.assertEqual(self.player.cleared, 1)
        self.assertIn("other one", self.convo.user_text)

    async def test_a_late_word_of_your_question_does_not_stop_him(self):
        self.convo.over = False
        self.convo.model_text = "The weather tomorrow is sunny with a light wind."
        await self.hear("and in Durban")
        self.assertEqual(self.player.cleared, 0)

    async def test_the_rest_of_an_unfinished_answer_is_dropped_but_not_the_next_one(self):
        self.convo.answer.complete = False
        await self.hear("no wait")
        self.assertTrue(self.convo.drop_audio)
        await self.session._on_content(NS(interrupted=True, input_transcription=None, output_transcription=None, model_turn=None), self.player,
                                       self.convo, self.lines.append)
        self.assertFalse(self.convo.drop_audio)

    async def test_his_own_words_never_stop_him_and_twice_shuts_the_microphone(self):
        self.convo.model_text = "The weather tomorrow is sunny with a light wind."
        await self.hear("tomorrow is sunny")
        self.assertEqual((self.player.cleared, self.convo.user_text, self.convo.source.echo), (0, "", "on"))
        await self.hear("a light wind")
        self.assertEqual((self.player.cleared, self.convo.source.echo), (0, None))
        with mock.patch.object(self.session, "echo_factory", lambda: "again"):
            self.assertIsNone(self.session._echo(self.lines.append))


if __name__ == "__main__":
    unittest.main()
