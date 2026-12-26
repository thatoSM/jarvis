"""Runs Brain against the REAL google-genai SDK, talking to a tiny local fake Gemini server.
The other tests replace the SDK entirely; this one proves our tools work through the SDK's own
schema building and automatic function calling. Run by tests/test_sdk_flow.py in a separate
process (so it can't mix with the other tests' fake SDK). No internet or API key needed."""
import json
import os
import sys
import tempfile
import threading
import time
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest import mock

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "sdk.db")
os.environ["JARVIS_LATENCY_LOG"] = os.path.join(tempfile.mkdtemp(), "latency.log")
os.environ["GEMINI_API_KEY"] = "fake-key"
os.environ["JARVIS_UNDER_TEST"] = "1"  # a real Windows PC must not get key presses from a test

REQUESTS = []
GATE = threading.Event()  # opened by the client once it has received the first sentence
HELD = []  # per "slow" request: True if the client got the first sentence while the server was still holding back


def send_slowly(handler):
    """Server-sent events with NO Content-Length: sends sentence one, flushes, waits for the client to confirm it
    arrived, only then sends sentence two. A client that buffers the whole answer never opens the gate."""
    handler.send_response(200)
    handler.send_header("Content-Type", "text/event-stream")
    handler.end_headers()

    def event(text):
        handler.wfile.write(f"data: {json.dumps(_reply([{'text': text}]))}\r\n\r\n".encode())
        handler.wfile.flush()
    event("First sentence. ")
    HELD.append(GATE.wait(5))
    event("Second sentence.")


def _reply(parts):
    return {"candidates": [{"content": {"role": "model", "parts": parts}, "finishReason": "STOP"}]}


class FakeGemini(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        REQUESTS.append(body)
        last = body["contents"][-1]["parts"][0]
        if last.get("text") == "the line drops":  # accepted, then nothing at all
            time.sleep(4)
            return
        if last.get("text") == "stream slowly":
            return send_slowly(self)
        if "functionResponse" in last:  # the SDK ran our tool and sent the result back
            out = _reply([{"text": "Done: " + json.dumps(last["functionResponse"]["response"])}])
        else:
            out = _reply([{"functionCall": {"name": "open_app", "args": {"app_name": "notepad"}}}])
        if "streamGenerateContent" in self.path:  # server-sent events: one "data:" line per chunk
            parts = out["candidates"][0]["content"]["parts"]
            if "text" in parts[0]:  # split the text so the client really gets two chunks
                words = parts[0]["text"]
                cut = words.index(" ") + 1
                chunks = [_reply([{"text": words[:cut]}]), _reply([{"text": words[cut:]}])]
            else:
                chunks = [out]
            data = "".join(f"data: {json.dumps(c)}\r\n\r\n" for c in chunks).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeGemini)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"

    from google import genai
    from google.genai import types

    real_client = genai.Client
    genai.Client = lambda api_key=None: real_client(api_key=api_key, http_options=types.HttpOptions(base_url=url))

    from jarvis import confirm
    from jarvis.brain import Brain
    from jarvis.tools import apps as _apps
    _apps._needs_question = lambda name: True  # opening an app no longer asks (PR 4); this check is about the yes/no flow
    from jarvis.tools import ALL_TOOLS

    brain = Brain(fresh=True)

    confirm.set_confirmer(lambda question: True)
    with mock.patch("jarvis.tools.apps.subprocess.Popen") as popen:
        answer = brain.ask("open notepad")
    assert popen.called, "open_app never ran: the SDK did not call our tool"
    assert "Opened notepad" in answer, answer
    answer_one = answer

    declared = {d["name"] for t in REQUESTS[0]["tools"] for d in t["functionDeclarations"]}
    expected = {f.__name__ for f in ALL_TOOLS} | {"end_conversation"}
    assert declared == expected, f"Gemini was sent {sorted(declared)}, expected {sorted(expected)}"

    confirm.set_confirmer(lambda question: False)  # a "no" must stop the real function
    with mock.patch("jarvis.tools.apps.subprocess.Popen") as popen:
        answer = brain.ask("open notepad again")
    assert not popen.called, "open_app ran even though the user said no"
    assert "said no" in answer, answer

    # A new Brain (like restarting Jarvis) must NOT replay turns where an action was confirmed:
    # replaying "open notepad" made Jarvis offer to open it again on an unrelated question
    confirm.set_confirmer(lambda question: True)
    count = len(REQUESTS)
    with mock.patch("jarvis.tools.apps.subprocess.Popen"):
        Brain().ask("hello again")
    replayed = [c["parts"][0].get("text") for c in REQUESTS[count]["contents"]]
    assert replayed == ["hello again"], f"action turns were replayed: {replayed}"
    # Streaming (what the voice modes use): sentences arrive while the tool still works through the SDK
    sentences, timings = [], {}
    confirm.set_confirmer(lambda question: True)
    confirm.begin_turn()  # (calling the backend directly, so open the utterance ourselves)
    with mock.patch("jarvis.tools.apps.subprocess.Popen") as popen:
        answer = brain.backends[0].ask("open notepad please", on_sentence=sentences.append, timings=timings)
    assert popen.called, "streamed request never ran open_app"
    assert sentences and " ".join(sentences) == answer, (sentences, answer)
    assert "first_token" in timings and "first_sentence" in timings, timings
    confirm.set_confirmer(lambda question: False)  # the yes/no guard must hold while streaming too
    confirm.begin_turn()
    with mock.patch("jarvis.tools.apps.subprocess.Popen") as popen:
        answer = brain.backends[0].ask("open notepad once more", on_sentence=sentences.append, timings={})
    assert not popen.called and "said no" in answer, answer
    # The real SDK must hand over sentence one while the server is still holding back sentence two
    got = []

    def first_sentence(sentence):
        got.append((sentence, GATE.is_set()))
        GATE.set()
    confirm.begin_turn()
    answer = brain.backends[0].ask("stream slowly", on_sentence=first_sentence, timings={})
    assert HELD == [True], "Gemini's first sentence did not arrive while the server was still writing (not streaming)"
    assert got[0] == ("First sentence.", False), got
    assert answer == "First sentence. Second sentence.", answer
    # The line drops in the middle of a request: the real SDK lets go in time and the brain on this PC answers the same words
    from jarvis import config
    asked = []
    brain.backends = [brain.backends[0], SimpleNamespace(name="ollama", load_history=lambda: None,
                                                         ask=lambda text, **kw: asked.append(text) or "Answered here.")]
    brain._down, brain.precheck, brain.probe = {}, None, lambda: True
    began = time.monotonic()
    with mock.patch.object(config, "GEMINI_TIMEOUT", 1.0):
        answer = brain.ask("the line drops", on_sentence=lambda s: None)
    assert (answer, asked) == ("Answered here.", ["the line drops"]), (answer, asked)
    assert time.monotonic() - began < 3, "Gemini was waited for too long"
    print("sdk flow ok")


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    main()
