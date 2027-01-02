"""Replay of the real PC log, 2026-12-22 09:44-09:59: dropped and silent Live lines, "hey Jarvis" while he was quiet,
missed wake calls and a full-screen app counted as a game. The connection is fake. Real-voice results are NOT TESTED."""
import asyncio
import contextlib
import sys
import types as _t
import unittest
from types import SimpleNamespace as NS
from unittest import mock

import numpy as np

import test_commands  # noqa: F401  (fake SDK first)
sys.modules.setdefault("sounddevice", _t.ModuleType("sounddevice"))  # CI has no audio library
from jarvis import config, gpumanager, live, stopflag, wake
from tests.test_live import FakePlayer, FakeSession, FakeSource, audio, content, msg, said

ALREADY = "1008 None. BidiGenerateContent session is already connected to an existing client"


class APIError(Exception):
    def __init__(self, text, code=1008):
        super().__init__(text)
        self.code = code


def handle(token="tok-1"):
    return msg(session_resumption_update=NS(new_handle=token, resumable=True))


def heard(text):
    return msg(server_content=content(input_transcription=said(text)))


def reply(text):
    return msg(server_content=content(output_transcription=said(text), model_turn=audio(), turn_complete=True))


def call(tool, **args):
    return msg(tool_call=NS(function_calls=[NS(name=tool, id=tool, args=args)]))


class Dies(FakeSession):
    """Plays its script, then the socket fails."""

    async def receive(self):
        if not self.scripts:
            await asyncio.sleep(0.1)
            raise APIError("APIError 1011 internal error", 1011)
        async for m in super().receive():
            yield m


class Connect:
    """One entry per connection attempt: a session, or the error that attempt raises."""

    def __init__(self, *plan):
        self.plan, self.configs = list(plan), []

    def __call__(self, model, config):
        self.configs.append(config)
        item = self.plan.pop(0) if self.plan else APIError(ALREADY)

        class CM:
            async def __aenter__(self_):
                if isinstance(item, BaseException):
                    raise item
                return item

            async def __aexit__(self_, *a):
                return False
        return CM()

    def handles(self):
        return [c.session_resumption.handle for c in self.configs]


class Base(unittest.TestCase):
    def setUp(self):
        stopflag.clear()
        stopflag.begin_task()
        for name, value in (("GEMINI_API_KEY", config.GEMINI_API_KEY or "fake"), ("FOLLOWUP_SECONDS", 0.4),
                            ("LIVE_NO_SPEECH_SECONDS", 1.0), ("LIVE_INTERRUPT", True)):
            p = mock.patch.object(config, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(stopflag.clear)
        self.spoke, self.lines, self.slept = [], [], []

    def session(self, connect, **kw):
        s = live.LiveSession(connect=connect, source_factory=kw.pop("source", FakeSource), player_factory=FakePlayer,
                             models=["m"], probe=lambda: True, **kw)
        s.local_speak = self.spoke.append
        s.retry_delays = (0.01, 0.02, 0.04)
        return s

    def run_talk(self, s):
        with mock.patch.object(live.memory, "save_message"):
            return s.converse(None, say=self.lines.append)


class Reconnect(Base):
    def first(self):
        return Dies([[handle(), heard("what is a moon"), reply("A rock that circles a planet.")]])

    def test_the_resume_is_retried(self):
        second = FakeSession([[reply("Still here.")]])
        connect = Connect(self.first(), APIError(ALREADY), APIError(ALREADY), second)
        self.run_talk(self.session(connect))
        self.assertEqual(connect.handles(), [None, "tok-1", "tok-1", "tok-1"])
        self.assertEqual(self.spoke, [], "no local voice")

    def test_a_fresh_session_with_a_recap_when_resume_keeps_failing(self):
        fresh = FakeSession([[reply("Back.")]])
        connect = Connect(self.first(), *[APIError(ALREADY)] * 4, fresh)
        s = self.session(connect)
        self.run_talk(s)
        self.assertEqual(connect.handles(), [None] + ["tok-1"] * 4 + [None])
        recap = connect.configs[-1].system_instruction
        self.assertIn("what is a moon", recap)
        self.assertIn("A rock that circles a planet.", recap)
        self.assertEqual(self.spoke, [])
        self.assertTrue(s.available(), "not marked down")

    def test_everything_failed_with_nothing_pending_is_handed_over_quietly(self):
        connect = Connect(self.first())
        s = self.session(connect)
        self.run_talk(s)
        self.assertEqual(len(connect.configs), 6)  # first, resume + 3 retries, fresh
        self.assertEqual((self.spoke, s.dropped, s.unanswered), ([], True, []))  # LiveVoiceLoop carries the chat on
        self.assertFalse(s.available())

    def test_the_real_code_and_text_are_logged(self):
        with mock.patch.object(live.geminilog, "record") as record:
            self.run_talk(self.session(Connect(self.first())))
        text = " ".join(self.lines) + " " + " ".join(str(c.args) for c in record.call_args_list)
        self.assertIn("1011", text)
        self.assertIn("already connected", text)

    def test_a_pc_action_that_already_ran_is_not_run_again(self):
        ran = []

        def open_app(name: str) -> str:
            """Open an app.

            Args:
                name: which
            """
            ran.append(name)
            return "opened"

        def get_time() -> str:
            """The time."""
            ran.append("time")
            return "14:00"

        first = Dies([[handle(), heard("open notepad and tell me the time"), call("open_app", name="notepad"), call("get_time")]])
        second = FakeSession([[call("open_app", name="notepad"), call("get_time"), reply("Done.")]])
        connect = Connect(first, *[APIError(ALREADY)] * 4, second)
        self.run_talk(self.session(connect, tools=[open_app, get_time]))
        self.assertEqual(ran, ["notepad", "time", "time"], "the action once; a read-only tool may run again")
        self.assertIn("already", second.tool_responses[0].response["result"].lower())
        self.assertIn("open_app", connect.configs[-1].system_instruction)


class Speech:
    """Fake local voice detector: any loud block is clear speech."""

    def process(self, frame):
        return 1.0 if np.abs(frame).mean() > 0.01 else 0.0

    def reset(self):
        pass


class Talking:
    """A microphone that hears a short sentence, then quiet, again and again."""

    loud_blocks, quiet_blocks = 6, 6

    def __init__(self, mic, muted):
        self.stopped = False

    def start(self, on_chunk):
        loud, quiet = np.full(2048, 3000, np.int16).tobytes(), np.zeros(2048, np.int16).tobytes()

        async def speak():
            while not self.stopped:
                for block in [loud] * self.loud_blocks + [quiet] * self.quiet_blocks:
                    on_chunk(block)
                    await asyncio.sleep(0.02)
        self.task = asyncio.get_running_loop().create_task(speak())

    def stop(self):
        self.stopped = True


class Pausing(Talking):
    """Speaks, then really stops for longer than the line is given, again and again."""
    loud_blocks, quiet_blocks = 6, 60


class SilentLine(Base):
    def talk(self, *sessions):
        connect = Connect(*sessions)
        s = self.session(connect, source=Pausing)
        s.vad_factory, s.unheard_seconds = Speech, 0.3
        with mock.patch.object(config, "LIVE_VOICE_LEVEL", 0.02), mock.patch.object(config, "LIVE_MAX_SECONDS", 3.0), \
                mock.patch.object(config, "LIVE_NO_SPEECH_SECONDS", 2.0):
            self.run_talk(s)
        return connect

    def test_speech_and_nothing_from_google_reconnects(self):
        connect = self.talk(FakeSession([[handle()]]), FakeSession([[heard("hello"), reply("Hello.")]]))
        self.assertGreaterEqual(len(connect.configs), 2)
        self.assertTrue(any("nothing from Google" in line for line in self.lines))

    def test_tv_noise_cannot_loop(self):
        connect = self.talk(*[FakeSession([]) for _ in range(8)])
        self.assertEqual(len(connect.configs), 2, "one reconnect, then nothing until Google says something")


class CallingHimWhenQuiet(Base):
    def stop_reason(self, script, reason="voice: hey jarvis"):
        fire = []

        class Watcher:
            def start(self_):
                asyncio.get_running_loop().call_later(0.3, fire[0], reason)

            def stop(self_):
                pass

        def factory(mic, on_stop):
            fire.append(on_stop)
            return Watcher()
        s = self.session(Connect(FakeSession([script])), interrupt_factory=factory)
        with mock.patch.object(live.status, "publish") as publish:
            self.run_talk(s)
        return [c.args[0] for c in publish.call_args_list]

    def test_hey_jarvis_in_a_quiet_line_is_a_call(self):
        states = self.stop_reason([heard("hello"), reply("Hello.")])
        self.assertFalse(stopflag.is_stopped())
        self.assertEqual(states[-2:], ["listening", "idle"])
        self.assertTrue(any("he is listening" in line for line in self.lines))

    def test_the_word_stop_still_stops(self):
        self.stop_reason([heard("hello"), reply("Hello.")], "voice (Whisper heard stop): 'stop'")
        self.assertTrue(stopflag.is_stopped())

    def test_hey_jarvis_while_a_tool_runs_still_stops(self):
        def pc_wait() -> str:
            """Wait."""
            import time
            time.sleep(0.8)
            return "ok"
        fire = []

        class Watcher:
            def start(self_):
                asyncio.get_running_loop().call_later(0.3, fire[0], "voice: hey jarvis")

            def stop(self_):
                pass
        s = self.session(Connect(FakeSession([[heard("wait"), call("pc_wait"), reply("Stopped.")]])), tools=[pc_wait],
                         interrupt_factory=lambda mic, on_stop: fire.append(on_stop) or Watcher())
        self.run_talk(s)
        self.assertTrue(any("stop requested" in line for line in self.lines))


class Mic(contextlib.AbstractContextManager):
    def __init__(self, scores):
        self.scores, self.i = scores, 0

    def read(self, n):
        return np.zeros((n, 1), np.float32), False

    def __exit__(self, *a):
        return False


class WakeRule(unittest.TestCase):
    def wakes(self, scores, said_text=""):
        listener = wake.WakeListener.__new__(wake.WakeListener)
        listener.log = lambda *a: None
        queue = list(scores) + [0.0] * 40
        listener.wake = NS(predict=lambda chunk: {"hey_jarvis": queue.pop(0) if queue else 0.0}, reset=lambda: None)
        speech = [1.0] * 20
        listener.vad = NS(process=lambda f: speech.pop(0) if speech else 0.0, reset=lambda: None)
        listener.gain, listener.fixed_gain = None, 1.0
        stt = NS(last=NS(text=said_text), plain=lambda audio: said_text)
        listener.transcribe = stt.plain if said_text else None
        listener.mic = NS(listen=lambda dtype: Mic(scores))
        with mock.patch.object(config, "WAKE_DEBUG", False), mock.patch.object(wake.wakelog, "log_trigger"):
            return listener.wait_for_wake_word(timeout=0.3)

    def test_one_strong_frame_wakes(self):
        self.assertTrue(self.wakes([0.1, 0.90, 0.1]))
        self.assertTrue(self.wakes([0.62]))

    def test_two_medium_frames_wake_and_one_does_not(self):
        self.assertTrue(self.wakes([0.52, 0.55]))
        self.assertFalse(self.wakes([0.55]))

    def test_one_medium_frame_plus_a_near_name_wakes(self):
        self.assertTrue(self.wakes([0.1, 0.55], "Hey Travis"))

    def test_hey_travis_with_a_low_score_does_not_wake(self):
        self.assertFalse(self.wakes([0.1, 0.45], "Hey Travis"))


class Games(unittest.TestCase):
    def test_a_full_screen_app_is_not_a_game(self):
        for state in (2, 4, 5):
            self.assertFalse(gpumanager.game_running(query=lambda: state), state)
        self.assertTrue(gpumanager.game_running(query=lambda: 3))

    def test_the_true_reason_is_given(self):
        info = NS(temp_c=43, total_mb=6144, used_mb=5900)
        ok, why = gpumanager.fits("large-v3-turbo", info, gaming=False)
        self.assertFalse(ok)
        self.assertIn("video memory", why)


if __name__ == "__main__":
    unittest.main()
