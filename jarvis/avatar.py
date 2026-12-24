"""Optional avatar window (--avatar): the HoloLab guide head (or a built-in stylised head), lip-synced to Jarvis's voice.

How it fits together: this file runs a tiny web server on 127.0.0.1 and opens your default browser on it.
The page (avatar_web/) draws the GLB with three.js and asks /state ~30 times a second for two numbers:
how open the mouth is and how closed the eyelids are. ALL the maths is here in Python so tests can check it.
With no guide.glb the page draws its own simple head, so no download or extra file is needed.
Nothing here may ever stop Jarvis: every failure becomes one printed line and Jarvis carries on without a face.
"""
import json
import math
import mimetypes
import os
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import identity
from .config import ROOT

WEB_DIR = Path(__file__).resolve().parent / "avatar_web"
CACHE_PATH = ROOT / "data" / "avatar" / "guide.glb"  # data/ is gitignored
SIBLING_PATH = ROOT.parent / "hololab" / "public" / "avatar" / "guide.glb"

# Same numbers as hololab/src/guide/lipsync.ts, so the face behaves the same in both projects
GATE, GAIN = 0.01, 6.0  # loudness below GATE is silence; GAIN stretches speech to the 0..1 mouth range
ATTACK, RELEASE = 0.04, 0.16  # seconds: the mouth opens fast and closes slowly, which looks natural
BLINK_PERIOD, BLINK_SECONDS = 4.0, 0.16


def opening_from_rms(level, gate=GATE, gain=GAIN):
    """Loudness (0-1) -> mouth opening (0-1): a noise gate, then a gentle curve."""
    x = (level - gate) * gain
    return 0.0 if x <= 0 else min(1.0, math.sqrt(x))


def smooth_mouth(prev, target, dt):
    tau = ATTACK if target > prev else RELEASE
    return prev + (target - prev) * (1 - math.exp(-dt / tau))


def blink_value(t, period=BLINK_PERIOD, dur=BLINK_SECONDS):
    """0 = eyes open, 1 = closed. One smooth blink of `dur` seconds every `period` seconds."""
    phase = t % period
    return math.sin(math.pi * phase / dur) if phase < dur else 0.0


def rms_int16(audio):
    """Loudness 0-1 of a block of int16 samples (what Piper produces)."""
    n = len(audio)
    if n == 0:
        return 0.0
    return math.sqrt(sum((s / 32768.0) ** 2 for s in audio) / n)


class Face:
    """Turns loudness readings into the two numbers the page draws."""

    def __init__(self, level_fn, clock=time.monotonic):
        self.level_fn, self.clock = level_fn, clock
        self.mouth = 0.0
        self._last = None
        self._t0 = clock()

    def state(self):
        now = self.clock()
        dt = 0.033 if self._last is None else max(0.0, now - self._last)
        self._last = now
        try:
            level = float(self.level_fn())
        except Exception:  # a failing audio probe means a closed mouth, not a crash
            level = 0.0
        self.mouth = smooth_mouth(self.mouth, opening_from_rms(level), dt)
        return {"mouth": round(self.mouth, 3), "blink": round(blink_value(now - self._t0), 3)}


def find_glb(env=None, sibling=None, cache=None, log=print):
    """Return the path of guide.glb, or None if there is none (the built-in head is used then).
    Order: JARVIS_AVATAR_PATH, ..\\hololab, data\\avatar. Nothing is ever downloaded."""
    env = os.environ if env is None else env
    sibling = SIBLING_PATH if sibling is None else sibling
    cache = CACHE_PATH if cache is None else cache
    override = env.get("JARVIS_AVATAR_PATH", "").strip()
    if override:
        p = Path(override).expanduser()
        if p.is_file():
            return p
        log(f"Avatar: JARVIS_AVATAR_PATH points to a file that does not exist ({p}), so the built-in head is used.")
        return None
    for candidate in (sibling, cache):
        if candidate.is_file():
            return candidate
    return None


def choose_model(glb):
    """"glb" when we have a model file, otherwise the stylised head drawn by the page itself."""
    return "glb" if glb else "builtin"


def _handler(face, glb_path):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # keep the console for Jarvis

        def _send(self, code, body, ctype):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            host = (self.headers.get("Host") or "").split(":")[0]
            if host not in ("127.0.0.1", "localhost"):  # blocks DNS-rebinding from other websites
                return self._send(403, b"forbidden", "text/plain")
            path = self.path.split("?")[0]
            if path == "/state":
                return self._send(200, json.dumps(face.state()).encode(), "application/json")
            if path == "/info":  # tells the page which face to draw
                return self._send(200, json.dumps({"model": choose_model(glb_path)}).encode(), "application/json")
            if path == "/guide.glb" and glb_path:
                return self._send(200, Path(glb_path).read_bytes(), "model/gltf-binary")
            rel = "index.html" if path == "/" else path.lstrip("/")
            target = (WEB_DIR / rel).resolve()
            if WEB_DIR.resolve() not in target.parents or not target.is_file():  # no ../ tricks
                return self._send(404, b"not found", "text/plain")
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            if target.suffix == ".js":
                ctype = "text/javascript"
            body = target.read_bytes()
            if target.name == "index.html":
                body = identity.show(body.decode("utf-8")).encode("utf-8")
            self._send(200, body, ctype)

    return Handler


class Avatar:
    def __init__(self, server, url):
        self.server, self.url = server, url

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def start(speaker, env=None, open_browser=webbrowser.open, log=print):
    """Open the avatar. Returns an Avatar, or None if anything is missing. Never raises."""
    try:
        if speaker is None:
            log("Avatar off: it needs Jarvis's voice, which is off because of --mute or a missing voice.")
            return None
        glb = find_glb(env=env, log=log)  # None is fine: the page then draws the built-in head
        face = Face(speaker.playback_rms)  # loudness of the sound playing right now
        server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(face, glb))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_address[1]}/"
        if not open_browser(url):
            log(f"Avatar: could not open a browser by itself. Open this address yourself: {url}")
        else:
            log(f"Avatar window opened with the {'guide.glb' if glb else 'built-in'} head ({url}). Keep that window visible: browsers pause hidden pages.")
        return Avatar(server, url)
    except Exception as err:
        log(f"Avatar off: {err}")
        return None
