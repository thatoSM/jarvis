"""Replays a moment from the real PC log: what was heard and when -> which tools ran and what you heard back.

The model is scripted with the calls and sentences it made that day. Everything Jarvis does with them is the real code:
the Live loop's handling, the yes/no question (main.voice_confirmer), the checkpoint and the tool record.
Names, tab titles and other people's words are changed: this repository is public."""
import asyncio
import types
from types import SimpleNamespace as NS
from unittest import mock

import numpy as np

import conversation as conv  # fake SDK and sound library first
from jarvis import claims, config, confirm, live, main
from jarvis import result as res
from jarvis.tool_schema import to_ollama_tool  # noqa: F401  (tools keep their real names and arguments)

TYPES = NS(FunctionResponse=lambda name, id, response: NS(name=name, id=id, response=response))


class Speaker:
    """The voice that asks the yes/no question."""
    cues = None

    def __init__(self):
        self.said = []

    def speak(self, text):
        self.said.append(text)

    def wait(self):
        pass


class Replay(conv.Conversation):
    def __init__(self, test, commands=None):
        super().__init__(test, commands)
        claims.done.clear()
        self.ran, self.answers, self.listened, self.sent, self.results = [], [], [], [], []
        self.speaker = Speaker()
        self.marks = {}  # audio mark -> the sentence it was
        for name, value in (("SPEAK_COOLDOWN", 0.0), ("FOLLOWUP_SETTLE", 0.0)):
            patch = mock.patch.object(config, name, value)
            patch.start()
            test.addCleanup(patch.stop)
        confirm.set_confirmer(main.voice_confirmer(self._listen, self, self.speaker))
        test.addCleanup(confirm.set_confirmer, None)

        async def send_tool_response(function_responses):
            self.results += [(r.name, r.response["result"]) for r in function_responses]

        async def send_realtime_input(**kw):
            self.sent.append(kw.get("text", ""))
        self.c.session = NS(send_tool_response=send_tool_response, send_realtime_input=send_realtime_input)

    # --- your yes/no answers, in order ("" = he heard nothing) ---
    def _listen(self, prefix=(), *args, **kwargs):
        heard = self.answers.pop(0) if self.answers else ""
        self.listened.append(heard)
        self._heard = heard
        return np.full(16000, 0.1, dtype=np.float32) if heard else np.zeros(0, dtype=np.float32)

    def transcribe(self, audio):
        return self._heard

    # --- the script ---
    def tool(self, fn, name=None):
        self.s.tools[name or fn.__name__] = fn

    def fake(self, name, result="", question=None, seconds=0.0):
        """A stand-in for the PC: records the call, takes `seconds` on the clock and asks first when `question` is given."""
        def run(**kwargs):
            def act(**kw):
                self.ran.append((name, kw))
                self.t += seconds
                return result if isinstance(result, res.Result) else res.ok(result or "Done.", "scripted")
            act.__name__ = name
            if question:
                return confirm.destructive(lambda **kw: question)(act)(**kwargs)
            return act(**kwargs)
        self.s.tools[name] = run

    def hears(self, words, whisper=None):
        """Google writes down `words`; `whisper` is what this PC's own ears made of the same sound (None: not asked)."""
        if whisper is not None:
            self.s.transcribe = lambda audio: whisper
            self.s.local_matcher = self.s.local_matcher or (lambda text: False)
            self.s.local_handler = self.s.local_handler or (lambda text: None)
            self.s._recent.append(bytes(3200))

        async def go():
            content = NS(interrupted=False, turn_complete=False, input_transcription=NS(text=words), output_transcription=None,
                         model_turn=None)
            await self.s._on_content(content, self.p, self.c, self.lines.append)
            self.t += 1.0
            self.s._local_due(self.c, self.p, self.t, self.lines.append)
            while self.c.tool_tasks or self.c.checks:
                await asyncio.sleep(0.01)
        asyncio.run(go())

    def recv(self, *args, **kwargs):
        """As conversation.recv, and this PC finishes listening back before the next thing happens."""
        content_of, on_content = super().recv, self.s._on_content

        async def waited(*a):
            await on_content(*a)
            while self.c.checks:
                await asyncio.sleep(0.01)
        with mock.patch.object(self.s, "_on_content", waited):
            content_of(*args, **kwargs)

    def calls(self, name, **args):
        """The model calls one tool; returns what the model is handed back."""
        call = NS(function_calls=[NS(name=name, args=args, id=str(len(self.results)))])
        asyncio.run(self.s._on_tool_call(self.c.session, TYPES, call, self.c))
        return self.results[-1][1]

    def says(self, text, done=True):
        """The model says `text`. Returns True when you actually heard it."""
        self._mark += 1
        sound = conv.audio(self._mark % 250 + 1, 1.5)  # the length tells it from a relayed line
        self.recv(text=text, data=sound)
        if done:
            self.recv(turn_complete=True)
        self.relay()
        return sound in self.p.queue

    def relay(self):
        """A sentence the PC worked out itself is read to you."""
        if self.c.truth:
            self.say_waiting_line()

    def heard_by_you(self):
        """Every sentence that reached your ears: the model's (by the transcript), the PC's own and the questions."""
        lines = [line[len("Jarvis: "):] for line in self.lines if line.startswith("Jarvis: ")]
        return " | ".join(self.speaker.said + self.local_said + self.relayed + lines)

    def finish(self):
        self.playing_ends()
        self.p.queue.clear()
