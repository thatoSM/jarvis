"""The line to Google dies at every moment of a two-question chat, not at a few chosen ones: while you speak, before he
answers, half way through the answer, around a PC action, between questions. Google is a small stand-in that answers only what
it really received, so a lost word is a lost answer. Your real line and voice are NOT TESTED here."""
import asyncio
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace as NS
from unittest import mock

import numpy as np

import test_commands  # noqa: F401  (fake SDK first)
from jarvis import config, live, stopflag
from jarvis.voiceloop import State, VoiceLoop
from tests.test_live import FakePlayer, audio, content, msg, said
from tests.test_live_drops import APIError, Base, Connect, Speech, call, handle, heard

ASKED = ("what is a moon", "open notepad please")
LOUD, QUIET = [np.full(2048, 4000 + 3000 * i, np.int16).tobytes() for i in range(2)], np.zeros(2048, np.int16).tobytes()
BLOCKS = 6  # loud blocks in one question
EVENTS = 5  # what Google sends for each: your words, (the action,) two parts of the answer, the end


class Google:
    """One Google for all connections. The first line dies at `die` = (question, blocks heard) or (question, "event", n)."""

    def __init__(self, die, later=1000):
        self.die, self.later, self.lines, self.answered, self.rests = die, later, 0, [0, 0], []

    def connect(self):
        google = self

        def connector(model, config):
            google.lines += 1
            first = google.lines == 1
            ok = first or google.lines <= 1 + google.later
            return Connect(Line(google, first) if ok else APIError("1011 no"))(model, config)
        return connector


class Line:
    def __init__(self, google, dies):
        self.google, self.dies, self.got, self.texts, self.done = google, dies, [], [], [False, False]
        self.results, self.greeted = [], False

    async def send_realtime_input(self, audio=None, text=None, **_kw):
        if text is not None:
            self.texts.append(text)
        elif audio is not None:
            self.got.append(audio.data)
            loud = [LOUD.index(b) for b in self.got if b in LOUD]
            if loud and (loud[-1], loud.count(loud[-1])) == self.google.die:
                self.fail = True

    fail = False

    async def send_tool_response(self, function_responses):
        self.results.extend(function_responses)

    def heard_all(self, i):
        return self.got.count(LOUD[i]) >= BLOCKS and QUIET in self.got[len(self.got) - 1 - self.got[::-1].index(LOUD[i]):]

    async def receive(self):
        if not self.greeted:
            self.greeted = True
            yield handle()
        while True:
            await asyncio.sleep(0.004)
            if self.dies and self.fail:
                raise APIError("1011 internal error", 1011)
            if self.texts:
                self.google.rests.append(self.texts.pop(0))
                yield msg(server_content=content(output_transcription=said("the rest."), model_turn=audio(), turn_complete=True))
                i = next(n for n in (0, 1) if not self.google.answered[n])
                self.google.answered[i] += 1
                self.done[i] = True
                return
            i = next((n for n in (0, 1) if not self.done[n] and self.heard_all(n)), None)
            if i is None:
                continue
            self.done[i] = True
            for n in range(EVENTS):
                if self.dies and self.google.die == (i, "event", n):
                    raise APIError("1011 internal error", 1011)
                if n == 0:
                    yield heard(ASKED[i])
                elif n == 1 and i == 1:
                    yield call("open_app", name="notepad")
                    for _ in range(300):
                        if self.results:
                            break
                        await asyncio.sleep(0.01)
                elif n in (2, 3):
                    yield msg(server_content=content(output_transcription=said(f"part {n} of {i}. "), model_turn=audio()))
                elif n == 4:
                    self.google.answered[i] += 1
                    yield msg(server_content=content(turn_complete=True))
                await asyncio.sleep(0.01)
            return


def microphone(google):
    """Asks the first question, waits for its answer, asks the second. Never stops because the line is down."""
    class Mic:
        def __init__(self, mic, muted):
            self.stopped = False

        def start(self, on_chunk):
            async def speak():
                for i in (0, 1):
                    for block in [LOUD[i]] * BLOCKS:
                        on_chunk(block)
                        await asyncio.sleep(0.01)
                    while not self.stopped and not google.answered[i]:
                        on_chunk(QUIET)
                        await asyncio.sleep(0.02)
                    await asyncio.sleep(0.1)
            self.task = asyncio.get_running_loop().create_task(speak())

        def stop(self):
            self.stopped = True
    return Mic


MOMENTS = [(i, n) for i in (0, 1) for n in range(1, BLOCKS + 1)] + [(i, "event", n) for i in (0, 1) for n in range(EVENTS)]


class DropAnywhere(Base):
    def chat(self, die, later=1000):
        google, ran, spoke = Google(die, later), [], []

        def open_app(name: str) -> str:
            """Open an app.

            Args:
                name: which
            """
            ran.append(name)
            return "opened"
        s = live.LiveSession(connect=google.connect(), source_factory=microphone(google), player_factory=FakePlayer, models=["m"],
                             probe=lambda: True, tools=[open_app], clock=lambda: time.monotonic() // 0.1 * 0.1)  # Windows counts in steps too (16 ms)
        s.local_speak, s.retry_delays, s.vad_factory = spoke.append, (0.01, 0.02), Speech
        lines = []
        unavailable = False
        try:
            s.converse(None, say=lines.append)
        except live.LiveUnavailable as err:  # it died before Google said a word: the other way to hand over
            unavailable = True
            lines.append(repr(err))
        return NS(unavailable=unavailable, google=google, ran=ran, spoke=spoke, live=s, lines=lines, die=die)

    def all_moments(self, **kw):
        with mock.patch.object(live.memory, "save_message"), mock.patch.object(config, "LIVE_VOICE_LEVEL", 0.02), \
                mock.patch.object(config, "LIVE_MAX_SECONDS", 8.0), \
                mock.patch.object(live.geminilog, "record"), \
                mock.patch.object(live, "live_config", lambda *a, **k: NS()), ThreadPoolExecutor(6) as pool:
            return list(pool.map(lambda die: self.chat(die, **kw), MOMENTS))

    def test_google_comes_back(self):
        for r in self.all_moments():
            with self.subTest(die=r.die, log=r.lines[-12:]):
                acted = r.die[0] == 1 and r.die[1:] in (("event", 2), ("event", 3), ("event", 4))
                self.assertEqual(r.ran, ["notepad"], "the action once, never twice")
                self.assertEqual(r.spoke, [], "no other voice")
                if not acted:  # after an action nothing is asked again: Google resumes that turn by itself
                    self.assertEqual(r.google.answered, [1, 1], "each question answered once")

    def test_google_stays_away(self):
        for r in self.all_moments(later=0):
            question, *when = r.die
            with self.subTest(die=r.die, log=r.lines[-12:]):
                self.assertTrue(r.live.dropped or r.unavailable)
                if question == 1 and when in (["event", 2], ["event", 3], ["event", 4]):
                    self.assertEqual((r.ran, r.spoke, r.live.unanswered), (["notepad"], [live.BROKE], []))
                    continue
                kept = [round(float(np.abs(b).mean()) * 32768) for b in r.live.unanswered]
                self.assertEqual(r.spoke, [])
                self.assertGreaterEqual(kept.count(4000 + 3000 * question), when[0] if len(when) == 1 else BLOCKS, "this PC gets what you said")


class Handover(unittest.TestCase):
    """LiveVoiceLoop: which state and which words this PC goes on with."""

    def go(self, state=State.LISTENING, dropped=True, unanswered=(), fails=False, available=True):
        line = mock.Mock(dropped=dropped, unanswered=list(unanswered), lost_internet=False, carry_on=None)
        line.available.return_value = available
        if fails:
            line.converse.side_effect = live.LiveUnavailable("no")
        brain = mock.Mock()
        brain.take_notice.return_value = None
        loop = live.LiveVoiceLoop.__new__(live.LiveVoiceLoop)
        loop.live, loop.mic, loop.brain, loop.speaker, loop.prefix, loop.state = line, None, brain, None, ["start"], state
        loop._enter = lambda s, why="": setattr(loop, "state", s)
        with mock.patch.object(VoiceLoop, "_record_and_answer", side_effect=lambda: loop._enter(State.FOLLOWUP)) as here:
            loop._record_and_answer()
        return loop, line, brain, here.called

    def test_a_finished_chat_ends(self):
        loop, _line, _brain, here = self.go(dropped=False)
        self.assertEqual((loop.state, here), (State.IDLE, False))

    def test_a_dropped_chat_goes_on_without_the_wake_word(self):
        loop, line, brain, _here = self.go(unanswered=["words"])
        self.assertEqual((loop.state, loop.prefix), (State.LISTENING, ["words"]))
        brain.take_over.assert_called_once()  # it knows the chat so far
        self.assertIsNotNone(line.carry_on)
        self.assertEqual(self.go()[0].state, State.FOLLOWUP)

    def test_no_connection_answers_here_and_google_gets_the_next_turn(self):
        loop, line, _brain, here = self.go(fails=True)
        self.assertEqual((here, loop.prefix), (True, ["start"]))
        self.assertEqual(self.go(fails=True, unanswered=["start", "and more"])[0].prefix, ["start", "and more"])
        self.assertIsNotNone(line.carry_on)
        self.assertFalse(self.go(state=State.FOLLOWUP, dropped=False)[3], "back in Google's voice in the middle of the chat")
        self.assertTrue(self.go(available=False)[3])


class Bounded(Base):
    def test_a_dead_line_is_given_up_quickly(self):
        """Every connection hangs. Time is counted, not waited for."""
        now = [0.0]
        s = live.LiveSession(connect=Connect(), clock=lambda: now[0], models=["m"], probe=lambda: True)
        convo = live._Convo(s.clock)
        convo.handle, convo.cm = "tok", mock.AsyncMock()

        async def hang(*_a, **_k):
            now[0] += live.CONNECT_TIMEOUT
            raise TimeoutError("no answer")

        async def sleep(seconds):
            now[0] += seconds
        with mock.patch.object(s, "_open", hang), mock.patch.object(live.asyncio, "sleep", sleep), mock.patch.object(live.geminilog, "record"):
            with self.assertRaises(RuntimeError):
                asyncio.run(s._reconnect(convo, NS(clear=lambda: None, busy=lambda: False), lambda *_: None))
        self.assertLessEqual(now[0], 15)


if __name__ == "__main__":
    stopflag.clear()
    unittest.main()
