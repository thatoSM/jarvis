"""Runs Brain against the REAL google-genai SDK, talking to a tiny local fake Gemini server.
The other tests replace the SDK entirely; this one proves our tools work through the SDK's own
schema building and automatic function calling. Run by tests/test_sdk_flow.py in a separate
process (so it can't mix with the other tests' fake SDK). No internet or API key needed."""
import json
import os
import sys
import tempfile
import threading
from functools import partial
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "sdk.db")
os.environ["JARVIS_LATENCY_LOG"] = os.path.join(tempfile.mkdtemp(), "latency.log")
os.environ["GEMINI_API_KEY"] = "fake-key"

REQUESTS = []


def _reply(parts):
    return {"candidates": [{"content": {"role": "model", "parts": parts}, "finishReason": "STOP"}]}


class FakeGemini(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        REQUESTS.append(body)
        last = body["contents"][-1]["parts"][0]
        if "functionResponse" in last:  # the SDK ran our tool and sent the result back
            out = _reply([{"text": "Done: " + json.dumps(last["functionResponse"]["response"])}])
        else:
            out = _reply([{"functionCall": {"name": "open_app", "args": {"app_name": "notepad"}}}])
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def main():
    server = HTTPServer(("127.0.0.1", 0), FakeGemini)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"

    from google import genai
    from google.genai import types

    real_client = genai.Client
    genai.Client = lambda api_key=None: real_client(api_key=api_key, http_options=types.HttpOptions(base_url=url))

    from jarvis import confirm
    from jarvis.brain import Brain
    from jarvis.tools import ALL_TOOLS

    brain = Brain(fresh=True)

    confirm.set_confirmer(lambda question: True)
    with mock.patch("jarvis.tools.apps.subprocess.Popen") as popen:
        answer = brain.ask("open notepad")
    assert popen.called, "open_app never ran: the SDK did not call our tool"
    assert "Opened notepad" in answer, answer
    answer_one = answer

    declared = {d["name"] for t in REQUESTS[0]["tools"] for d in t["functionDeclarations"]}
    expected = {f.__name__ for f in ALL_TOOLS}
    assert declared == expected, f"Gemini was sent {sorted(declared)}, expected {sorted(expected)}"

    confirm.set_confirmer(lambda question: False)  # a "no" must stop the real function
    with mock.patch("jarvis.tools.apps.subprocess.Popen") as popen:
        answer = brain.ask("open notepad again")
    assert not popen.called, "open_app ran even though the user said no"
    assert "said no" in answer, answer

    # A new Brain (like restarting Jarvis) must replay the saved conversation to Gemini
    confirm.set_confirmer(lambda question: True)
    count = len(REQUESTS)
    with mock.patch("jarvis.tools.apps.subprocess.Popen"):
        Brain().ask("hello again")
    replayed = [c["parts"][0].get("text") for c in REQUESTS[count]["contents"]]
    assert replayed[:2] == ["open notepad", answer_one], f"history not replayed: {replayed}"
    print("sdk flow ok")


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    main()
