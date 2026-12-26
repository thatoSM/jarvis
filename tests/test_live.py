"""Gemini Live path with a fake Live session: no network, mic or speakers. Checks the setup, tool calls through the
yes/no guard, the follow-up window, saving the chat, and the fall-back to Whisper."""
import os
import subprocess
import sys
import tempfile
import types as pytypes
import unittest
from unittest import mock

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "live.db")

from jarvis import config, confirm, live, memory
from jarvis.request import Request
from jarvis.tools import ALL_TOOLS
from jarvis.voiceloop import State


def msg(**kw):
    base = dict(server_content=None, tool_call=None, go_away=None)
    base.update(kw)
    return pytypes.SimpleNamespace(**base)


def content(**kw):
    base = dict(interrupted=False, input_transcription=None, output_transcription=None, model_turn=None, turn_complete=False)
    base.update(kw)
    return pytypes.SimpleNamespace(**base)


def said(text):
    return pytypes.SimpleNamespace(text=text)


def audio(data=b"\0\0" * 100):
    return pytypes.SimpleNamespace(parts=[pytypes.SimpleNamespace(inline_data=pytypes.SimpleNamespace(data=data))])


class FakeSession:
    def __init__(self, scripts):
        self.scripts = list(scripts)  # one list of messages per receive() call
        self.sent_audio, self.tool_responses = [], []
        self.wait_for_tool_answer = True
        self.calls_asked = 0

    async def send_realtime_input(self, audio=None, **kw):
        self.sent_audio.append(audio)

    async def send_tool_response(self, function_responses):
        self.tool_responses.extend(function_responses)

    async def receive(self):
        if not self.scripts:
            import asyncio
            await asyncio.sleep(3600)
        import asyncio
        for m in self.scripts.pop(0):
            if isinstance(m, (int, float)):  # a pause, in seconds (lets other tasks, e.g. a tool call, run)
                await asyncio.sleep(m)
                continue
            yield m
            if getattr(m, "tool_call", None) is not None:
                self.calls_asked += len(m.tool_call.function_calls)
            if getattr(m, "tool_call", None) is not None and self.wait_for_tool_answer:
                # a real Gemini says nothing more until it has the tool result: wait for it
                for _ in range(500):
                    if len(self.tool_responses) >= self.calls_asked:
                        break
                    await asyncio.sleep(0.02)


class FakeConnect:
    def __init__(self, session=None, fail=None):
        self.session, self.fail, self.models = session, dict(fail or {}), []

    def __call__(self, model, config):
        self.models.append(model)
        outer = self

        class CM:
            async def __aenter__(self_):
                if model in outer.fail:
                    raise outer.fail[model]
                return outer.session

            async def __aexit__(self_, *a):
                return False
        return CM()


class FakePlayer:
    def __init__(self):
        self.audio = []

    def write(self, pcm):
        self.audio.append(pcm)

    def clear(self):
        self.audio.clear()

    def busy(self):
        return False

    def close(self):
        pass


class FakeSource:
    def __init__(self, mic, muted):
        self.muted = muted

    def start(self, on_chunk):
        on_chunk(b"\1\0" * 160)

    def stop(self):
        pass


class FakeTypes:
    """Stand-in for google.genai.types: other test files replace the SDK in sys.modules, so the real one is checked in a subprocess."""
    MediaResolution = pytypes.SimpleNamespace(MEDIA_RESOLUTION_LOW="LOW")

    def __getattr__(self, name):
        return lambda **kw: pytypes.SimpleNamespace(**kw)


live.LiveSession._types = lambda self: FakeTypes()


def make(session, fail=None, tools=None, models=None):
    connect = FakeConnect(session, fail)
    s = live.LiveSession(connect=connect, source_factory=FakeSource, player_factory=FakePlayer, tools=tools,
                         models=models or ["live-a", "live-b"], probe=lambda: True)
    return s, connect


class LiveTests(unittest.TestCase):
    def setUp(self):
        self._follow, config.FOLLOWUP_SECONDS = config.FOLLOWUP_SECONDS, 0.2
        self._ns, config.LIVE_NO_SPEECH_SECONDS = config.LIVE_NO_SPEECH_SECONDS, 1.0
        config.GEMINI_API_KEY = config.GEMINI_API_KEY or "fake"

    def tearDown(self):
        config.FOLLOWUP_SECONDS, config.LIVE_NO_SPEECH_SECONDS = self._follow, self._ns
        confirm.set_confirmer(None)

    def test_setup_with_the_real_sdk_has_audio_transcripts_and_every_tool(self):
        code = (
            "from google.genai import types\n"
            "from jarvis import live\n"
            "from jarvis.tools import ALL_TOOLS\n"
            "cfg = live.live_config(types)\n"
            "assert cfg.response_modalities == ['AUDIO']\n"
            "assert cfg.input_audio_transcription is not None and cfg.output_audio_transcription is not None\n"
            "assert cfg.realtime_input_config.activity_handling.value == 'NO_INTERRUPTION'\n"
            "names = [d.name for d in cfg.tools[0].function_declarations]\n"
            "assert names == [f.__name__ for f in ALL_TOOLS] + ['conversation_control'], names\n"
            "print('ok')\n")
        env = dict(os.environ, PYTHONPATH=str(config.ROOT), JARVIS_DB=os.path.join(tempfile.mkdtemp(), "x.db"))
        out = subprocess.run([sys.executable, "-c", code], cwd=config.ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(out.stdout.strip(), "ok", out.stderr[-800:])

    def test_one_exchange_is_played_printed_and_saved(self):
        session = FakeSession([[
            msg(server_content=content(input_transcription=said("what time is it"))),
            msg(server_content=content(model_turn=audio(b"\2\0" * 50), output_transcription=said("Half past two."))),
            msg(server_content=content(turn_complete=True))]])
        s, _ = make(session)
        lines = []
        with mock.patch.object(memory, "save_message") as save:
            n = s.converse(None, say=lines.append)
        self.assertEqual(n, 1)
        self.assertEqual([c.args[:2] for c in save.call_args_list], [("user", "what time is it"), ("model", "Half past two.")])
        self.assertIn("You: what time is it", lines)
        self.assertTrue(session.sent_audio)  # mic audio went out, 16 kHz
        self.assertEqual(session.sent_audio[0].mime_type, "audio/pcm;rate=16000")

    def test_silence_after_the_wake_word_closes_the_line(self):
        s, _ = make(FakeSession([]))
        self.assertEqual(s.converse(None, say=lambda *_: None), 0)

    def test_tool_call_runs_and_destructive_tool_asks_yes_no(self):
        calls, asked = [], []

        def get_time() -> str:
            """The time."""
            calls.append("time")
            return "14:30"

        @confirm.destructive("Delete {name}?")
        def delete_thing(name: str) -> str:
            """Delete it.

            Args:
                name: what
            """
            calls.append("delete " + name)
            return "deleted"

        def confirmer(q):
            asked.append(q)
            return False  # the user says no

        confirm.set_confirmer(confirmer)
        fc = lambda name, args, i: pytypes.SimpleNamespace(name=name, args=args, id=i)
        session = FakeSession([[
            msg(server_content=content(input_transcription=said("delete the thing"))),
            msg(tool_call=pytypes.SimpleNamespace(function_calls=[fc("get_time", {}, "1"), fc("delete_thing", {"name": "x"}, "2")])),
            msg(server_content=content(output_transcription=said("Okay."), model_turn=audio(), turn_complete=True))]])
        s, _ = make(session, tools=[get_time, delete_thing])
        s.converse(None, say=lambda *_: None)
        self.assertEqual(calls, ["time"])  # the user said no: delete never ran
        self.assertEqual(len(asked), 1)
        self.assertNotIn("delete the thing", asked[0])  # one short question: your sentence is not read back
        got = {r.name: r.response["result"] for r in session.tool_responses}
        self.assertEqual(got["get_time"], "14:30")
        self.assertIn("said no", got["delete_thing"])

    def test_unknown_tool_and_bad_arguments_do_not_crash(self):
        s, _ = make(FakeSession([]))
        self.assertIn("no tool", s._run_tool("nope", {}, Request()))
        self.assertIn("Wrong arguments", s._run_tool("get_time", {"bogus": 1}, Request()))

    def test_second_model_is_tried_when_the_first_is_not_found(self):
        session = FakeSession([[msg(server_content=content(input_transcription=said("hi"))),
                                msg(server_content=content(output_transcription=said("Hello."), model_turn=audio(), turn_complete=True))]])
        s, connect = make(session, fail={"live-a": RuntimeError("404 NOT_FOUND model")})
        s.converse(None, say=lambda *_: None)
        self.assertEqual(connect.models, ["live-a", "live-b"])
        self.assertEqual(s.model, "live-b")

    def test_connection_error_means_unavailable_and_backs_off(self):
        s, _ = make(None, fail={"live-a": OSError("network down")})
        with self.assertRaises(live.LiveUnavailable):
            s.converse(None, say=lambda *_: None)
        self.assertFalse(s.available())  # no hammering a dead connection for a minute

    def test_available_respects_switch_key_and_network(self):
        s, _ = make(None)
        self.assertTrue(s.available())
        s.probe = lambda: False
        self.assertFalse(s.available())
        s.probe = lambda: True
        old, config.LIVE_ENABLED = config.LIVE_ENABLED, False
        try:
            self.assertFalse(s.available())
        finally:
            config.LIVE_ENABLED = old


class LoopTests(unittest.TestCase):
    def test_loop_falls_back_to_whisper_when_live_is_unavailable(self):
        class Live:
            unanswered = []

            def available(self):
                return True

            def converse(self, *a, **k):
                raise live.LiveUnavailable("no key")

        loop = live.LiveVoiceLoop(None, None, None, None, None, say=lambda *_: None, live=Live(), mic=None)
        ran = []
        with mock.patch.object(live.VoiceLoop, "_record_and_answer", lambda self: ran.append(self.state)):
            loop.state = State.LISTENING
            loop._record_and_answer()
        self.assertEqual(ran, [State.LISTENING])  # the normal Whisper path took over


if __name__ == "__main__":
    unittest.main()
