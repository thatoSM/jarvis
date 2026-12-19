"""Proof that an answer really STREAMS all the way to the voice: the first sentence is spoken while the model
is still writing the rest. Each test holds the "model" back after its first sentence and only lets it go on once
the next stage has received that sentence. If anything buffered the whole answer, the test would wait and fail.
(Named to sort after test_commands.py: importing jarvis.brain earlier breaks that test's fake Gemini SDK.)"""
import os
import sys
import tempfile
import threading
import time
import types
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

import numpy as np

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "path.db")
os.environ["JARVIS_LATENCY_LOG"] = os.path.join(tempfile.mkdtemp(), "latency.log")
os.environ["GEMINI_API_KEY"] = "fake-key"

import json  # noqa: E402

for name in ("sounddevice", "piper_tts"):  # tts.py imports these; fakes if PortAudio/Piper are missing
    try:
        __import__(name)
    except Exception:
        sys.modules[name] = types.ModuleType(name)
sys.modules["sounddevice"].__dict__.setdefault("play", None)
sys.modules["piper_tts"].__dict__.setdefault("PiperVoice", object)

from jarvis import confirm, main, memory, tts  # noqa: E402
from jarvis.ollama_brain import OllamaBrain  # noqa: E402

HOLD_SECONDS = 5  # a streaming path needs milliseconds; this is only the "it never arrived" timeout
GATE = threading.Event()  # the fake server waits for it before sending the rest of the answer
SERVER_WAITED = []  # True per request if the gate opened in time, False if the server gave up


class SlowOllama(BaseHTTPRequestHandler):
    """Sends the first sentence, flushes, then waits for the client to say it received it. No Content-Length:
    a client that reads the body in one go (instead of line by line) would hang here."""

    def log_message(self, *args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200)
        self.end_headers()

        def line(text, done=False):
            self.wfile.write((json.dumps({"message": {"role": "assistant", "content": text}, "done": done}) + "\n").encode())
            self.wfile.flush()
        line("First sentence. ")
        SERVER_WAITED.append(GATE.wait(HOLD_SECONDS))
        line("Second sentence.")
        line("", done=True)


class OllamaStreamsToTheCallback(unittest.TestCase):
    def test_first_sentence_arrives_before_the_server_has_finished(self):
        server = HTTPServer(("127.0.0.1", 0), SlowOllama)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        GATE.clear()
        SERVER_WAITED.clear()
        memory.clear_messages()
        confirm.begin_turn()
        got = []

        def on_sentence(sentence):
            got.append((sentence, GATE.is_set()))
            GATE.set()  # "received the first sentence": only now does the fake server go on
        brain = OllamaBrain(host=f"http://127.0.0.1:{server.server_port}", model="fake:1b")
        answer = brain.ask("hi", on_sentence=on_sentence, timings={})
        self.assertEqual(SERVER_WAITED, [True], "Ollama's first sentence never reached us while the server was still writing")
        self.assertEqual(got[0], ("First sentence.", False))
        self.assertEqual(answer, "First sentence. Second sentence.")


class FakeSd:
    def __init__(self):
        self.started = threading.Event()

    def play(self, audio, rate):
        self.started.set()

    def wait(self):
        pass

    def stop(self):
        pass


class VoiceFromTheFirstSentence(unittest.TestCase):
    def test_voice_starts_playing_while_the_model_is_still_writing(self):
        """reply() -> Speaker.speak_part -> synthesis -> sound, with a model that pauses after sentence one."""
        sd = FakeSd()
        voice = types.SimpleNamespace(synthesize=lambda s: [types.SimpleNamespace(audio_int16_array=np.full(2205, 1000, dtype=np.int16), sample_rate=22050)])
        events = []

        class SlowBrain:
            timings = {}
            active = "fake"

            def ask(self, text, on_sentence=None):
                on_sentence("First sentence.")
                events.append(("audio before model finished", sd.started.wait(HOLD_SECONDS)))
                on_sentence("Second sentence.")
                return "First sentence. Second sentence."

        with mock.patch.object(tts, "sd", sd):
            speaker = tts.Speaker(voice=voice, engine="fake")
            started = time.perf_counter()
            main.reply(SlowBrain(), "hi", speaker)
        self.assertEqual(events, [("audio before model finished", True)])
        self.assertLess(time.perf_counter() - started, HOLD_SECONDS)
        self.assertEqual(speaker.played_text(), "First sentence. Second sentence.")


if __name__ == "__main__":
    unittest.main()
