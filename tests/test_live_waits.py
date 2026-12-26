"""How long he keeps quiet of his own accord once Google has begun to answer. Google writes an answer about three times faster than
it plays, and only says the turn is over when all of it would have been heard."""
import contextlib
import io
import time
import unittest
from unittest import mock

import test_commands  # noqa: F401  (installs the offline fakes)
import test_live
from test_permission_and_refusal import call, generated
from test_silent_and_split import Player, c, done, heard, m
from jarvis import config, live
from jarvis import result as res


def open_app(name: str = "notepad") -> str:
    """Open."""
    return res.ok("Opened Notepad.", "its window")


def pc_close_tab(name: str = "") -> str:
    """Close."""
    return res.failed("The tab is still open.", "still there", say="I could not close that tab.")


def answer(text, seconds):
    """Google's messages for an answer that plays for `seconds`."""
    words = text.split()
    parts = [" ".join(words[i:i + 3]) + " " for i in range(0, len(words), 3)]
    out = []
    for part in parts:
        piece = test_live.audio(b"\1\1" * int(live.RECV_RATE * seconds / len(parts)))
        out += [m(server_content=c(output_transcription=test_live.said(part), model_turn=piece)), seconds / len(parts) / 3]
    return [*out, generated(), seconds * 2 / 3, done()]


class Clocked(Player):
    first = None

    def write(self, pcm):
        self.first = self.first or time.monotonic()
        super().write(pcm)


def quiet_for(tool, text, seconds):
    """Seconds from Google's first words about the result to his first sound."""
    began = []

    def tool_with_time(*a, **kw):
        began.append(time.monotonic())
        return tool(*a, **kw)
    tool_with_time.__name__, tool_with_time.__doc__, tool_with_time.__annotations__ = tool.__name__, tool.__doc__, tool.__annotations__
    session = test_live.FakeSession([[heard("do that for me please"), call(tool.__name__), *answer(text, seconds)]])
    s, _ = test_live.make(session, tools=[tool_with_time])
    player = Clocked()
    s._player_factory, s.say_local = lambda: player, lambda line: None
    with mock.patch.object(config, "FOLLOWUP_SECONDS", 0.3), mock.patch.object(config, "GEMINI_API_KEY", "fake"), \
            mock.patch.object(config, "SPEAK_COOLDOWN", 0.05), mock.patch.object(live.memory, "save_message"), \
            contextlib.redirect_stdout(io.StringIO()):
        s.converse(None, say=lambda line: None)
    return player.first - began[0]


class NoWaitOfHisOwn(unittest.TestCase):
    def check(self, name, limit, *case):
        took = quiet_for(*case)
        print(f"[waits] {name}: {took:.2f} s")
        self.assertLess(took, limit)

    def test_a_short_answer(self):
        self.check("short answer after an action", 1.0, open_app, "Notepad is open now.", 1.5)

    def test_a_long_answer(self):
        self.check("long answer after an action", 1.5, open_app, "Notepad is open now, and it still has the shopping list you wrote yesterday in it, "
                   "so I left that text alone.", 7.0)

    def test_an_honest_failure(self):
        self.check("failed action", 1.5, pc_close_tab, "I could not close that tab, it is still open.", 3.0)


if __name__ == "__main__":
    unittest.main()
