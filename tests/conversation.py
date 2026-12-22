"""A scripted Live conversation: your words and Gemini's replies are written by the test, everything Jarvis does with them is
the real code. After every turn the rules are checked. This cannot prove what the real model says or what a real mic hears."""
import asyncio
import sys
import types
from types import SimpleNamespace as NS

import test_commands  # noqa: F401  (fake SDK first)
sys.modules.setdefault("sounddevice", types.ModuleType("sounddevice"))  # CI has no audio library
from jarvis import live, stopflag, wordstop

BLIND = ("can't see", "cannot see", "can not see", "no access to your screen")


class Player:
    def __init__(self, busy):
        self.queue, self.cleared, self.busy = [], 0, busy

    def write(self, pcm):
        self.queue.append(bytes(pcm))

    def clear(self):
        self.cleared += 1
        self.queue = []


def audio(mark, seconds):
    return bytes([mark, mark]) * int(live.RECV_RATE * seconds)


class Conversation:
    def __init__(self, test, commands=None):
        stopflag.clear()
        test.addCleanup(stopflag.clear)
        self.test, self.t, self.turns, self.stops = test, 100.0, 0, 0
        self.s = live.LiveSession(clock=lambda: self.t)
        self.c = live._Convo(lambda: self.t)
        self.p = self.s._player = Player(lambda: self.t < self.c.play_end)
        self.s.spoken_now = lambda: self.s.his_words(self.c)
        self.local_said, self.lines, self.relayed = [], [], []
        self.s.local_speak = self.local_said.append
        self.commands = commands or {}
        self.s.local_handler = lambda text: self.commands.get(text.strip().lower().rstrip(".?!"))
        self._mark = 1

    # --- the pieces ---
    def recv(self, said=None, text=None, data=None, turn_complete=False, interrupted=False):
        content = NS(interrupted=interrupted, turn_complete=turn_complete,
                     input_transcription=NS(text=said) if said else None,
                     output_transcription=NS(text=text) if text else None,
                     model_turn=NS(parts=[NS(inline_data=NS(data=data))]) if data else None)
        asyncio.run(self.s._on_content(content, self.p, self.c, self.lines.append))

    def settle(self, seconds=1.0):
        self.t += seconds
        self.s._local_due(self.c, self.p, self.t, self.lines.append)

    def playing_ends(self):
        self.t = max(self.t, self.c.play_end) + 5.0

    def feed_back(self, words):
        """The mic hears his own voice while he talks: it must change nothing."""
        before, cleared = self.c.user_text, self.p.cleared
        self.recv(said=words)
        self.test.assertEqual(self.c.user_text, before, f"his own words were taken as yours: {words!r}")
        self.test.assertIsNone(wordstop.decide(words, self.s.spoken_now()), f"his own words stopped him: {words!r}")
        self.test.assertEqual(self.p.cleared, cleared)

    def stop(self):
        self.stops += 1
        stopflag.request_stop("you said stop", self.t)
        self.s._handle_stop(self.c, self.p, self.lines.append)

    # --- one turn ---
    def turn(self, you, he, seconds=2.0, echo=None, interrupted=False, listen=True):
        """You say `you`, Gemini answers `he`. Returns the Gemini audio that was actually queued for this turn."""
        self.turns += 1
        self._mark += 1
        local_before, cleared_before = len(self.local_said), self.p.cleared
        queued_before = len(self.p.queue)
        self.recv(said=you)
        self.settle()
        self.recv(text=he, data=audio(self._mark, seconds))
        if interrupted:  # the server thinks it heard something
            self.recv(interrupted=True)
        if echo:
            self.feed_back(echo)
        self.recv(turn_complete=True)
        self.say_waiting_line()
        new = self.p.queue[queued_before:] if self.p.cleared == cleared_before else list(self.p.queue)
        spoke_locally = len(self.local_said) > local_before
        self.test.assertFalse(spoke_locally and new, f"two voices answered {you!r}")
        self.test.assertTrue(spoke_locally or new or not he, f"nobody answered {you!r}")
        self.check()
        if listen:
            self.playing_ends()
        return b"".join(new)

    def say_waiting_line(self):
        """A line the PC worked out (a local command's answer) goes to Gemini, who says it in his own voice."""
        if not self.c.truth:
            return
        sent = []

        async def send_realtime_input(**kw):
            sent.append(kw["text"])
        self.c.session = NS(send_realtime_input=send_realtime_input)
        asyncio.run(self.s._relay_due(None, self.c, self.p, self.t, self.lines.append))
        line = sent[0].split('nothing else: "', 1)[1].rstrip('"')
        self.relayed.append(line)
        self._mark += 1
        self.recv(text=line, data=audio(self._mark, 1.0))
        self.recv(turn_complete=True)

    def check(self):
        self.test.assertEqual(self.p.cleared <= self.stops * 2, True, "an answer was cut although you did not stop him")
        said = " ".join(self.local_said + [l for l in self.lines if l.startswith("Jarvis:")]).lower()
        for phrase in BLIND:
            self.test.assertNotIn(phrase, said)
