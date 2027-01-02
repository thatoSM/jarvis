"""Record the app's HUD as a short video, with made-up data: no microphone, no model, nothing of yours.

    python tools/hud_video.py hud.mp4            (needs: pip install playwright, a Chromium, and ffmpeg)
    python tools/hud_video.py --stills folder    (a few pictures only)
    python tools/hud_video.py --clips folder     (one 30 s clip for each state, and one full run)

It loads the real page (jarvis.appwindow.page()) with a pretend Jarvis behind it and steps its clock one frame at a time,
so the video is smooth even on a machine with no graphics card."""
import argparse
import json
import math
import os
import random
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

FPS, SIZE = 30, {"width": 1280, "height": 760}
LIVE = {"cpu": 23, "ram_used": 7.4, "ram_total": 16.0, "disk_free": 210, "disk_total": 476, "cpu_temp": 52, "fans": [["CPU fan", 1180]],
        "gpu": {"load": 31, "temp": 48, "fan": 34, "name": "Graphics card"}, "net": [2.4, 0.3], "why_no_temp": "", "game": False}
STUB = """window.HUDTEST=true;window.FAKE_LIVE=%s;
window.pywebview={api:new Proxy({live:async()=>window.FAKE_LIVE,boot:async()=>({parts:[],open:''}),timeline:async()=>({now:Date.now()/1000,samples:[],events:[]}),
 screen:async()=>''},{get:(t,k)=>t[k]||(async()=>'')})};""" % json.dumps(LIVE)

ASK = "Research solar panels for my house, and set a timer for the tea"
ANSWER = "Your research is ready. Six panels would cover most of a day's use, and the tea has four minutes left."
STEPS = ["web search: solar panel prices", "open website: a supplier's price list", "set timer: 5, tea", "pc read screen: the quote"]
SOURCES = [("Rooftop solar: what a home really uses", "example.org"), ("Panel prices compared this month", "example.net"),
           ("Inverters and batteries, explained", "example.com"), ("Registration rules for home solar", "example.gov"),
           ("A year with six panels: the numbers", "example.blog")]
NEWS = [{"title": "Grid operator announces a new window for home solar registration", "url": "https://example.org/1", "topic": "home solar",
         "source": "Example News", "sites": 3, "when": 0},
        {"title": "Battery prices fall again as supply catches up", "url": "https://example.org/2", "topic": "home solar",
         "source": "Sample Times", "sites": 2, "when": 0}]
LENGTH = 40.0
CLIP = 30.0
STATES = ("idle", "listening", "thinking", "acting", "speaking", "waiting", "full-run")


def scene(t, now):
    """What Jarvis "is doing" at second t: (the feed, loudness of you and him, the PC's readings)."""
    feed = {"state": "idle", "name": "Jarvis", "heard": "", "answer": "", "steps": [], "research": None, "news": [], "reminders": [],
            "quiet": "", "earth": False, "calm": False, "paused": False, "camera": {"on": False}}
    live, mic, voice = dict(LIVE), 0.0, 0.0
    speech = lambda: max(0.0, min(1.0, 0.45 + 0.35 * math.sin(t * 11) + 0.25 * math.sin(t * 27 + 1)) * (0.2 if math.sin(t * 3.1) < -0.72 else 1.0))
    if 3 <= t < 8:  # you talk
        feed.update(state="listening", heard=ASK[:int((t - 3.4) * 16)] if t > 3.4 else "")
        mic = speech() if 3.3 < t < 7.4 else 0.05
    if t >= 8:
        feed["heard"] = ASK
    if 8 <= t < 11:
        feed["state"] = "thinking"
    if 11 <= t < 19:
        feed["state"] = "acting"
    if 11 <= t < 33:
        feed["steps"] = [{"text": text, "state": "done" if t > 13 + i * 1.8 else "running"} for i, text in enumerate(STEPS) if t > 11 + i * 1.8]
    if 12 <= t < 24:
        found = min(len(SOURCES), int((t - 12) / 1.1))
        step = ("planning" if t < 13 else "searching for solar panel prices" if t < 15 else "reading 8 pages" if t < 18
                else "writing the answer" if t < 20 else "saving")
        feed["research"] = {"topic": "Solar panels for a home", "step": step, "status": "done" if t >= 20.5 else "running",
                            "sources": [{"title": a, "site": b} for a, b in SOURCES[:found]]}
    if 16 <= t < 36:
        feed["reminders"] = [{"label": "Tea", "ends": now + 300 - (t - 16), "at": False},
                             {"label": "Call the dentist", "ends": now + 5400, "at": True}]
    if 19 <= t < 27:
        feed.update(state="speaking", answer=ANSWER)
        voice = speech() if t < 25.6 else 0.0
    if 27 <= t < 33:
        feed.update(answer=ANSWER, news=NEWS, heard="Any news on that, and how is the PC doing?", state="speaking", earth=t >= 29.5)
        voice = speech() * 0.8
        if t >= 28.5:
            live.update(cpu=64, cpu_temp=71, ram_used=14.9, gpu={"load": 77, "temp": 84, "fan": 62}, net=[11.8, 0.9])
    if 33 <= t < 37:
        feed.update(state="waiting", heard="Delete the old report", quiet="it is quiet hours (22:00 to 07:00)")
    if 37 <= t:
        feed.update(state="idle", heard="", answer="")
    return feed, {"mic": round(mic, 3), "voice": round(voice, 3)}, live


def open_page(p, root_html):
    from jarvis import appwindow
    earth = json.dumps(appwindow.Api().earth_maps())
    exe = os.getenv("CHROMIUM_PATH") or None
    browser = p.chromium.launch(executable_path=exe, args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
    page = browser.new_page(viewport=SIZE)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.add_init_script(STUB + "window.pywebview.api.earth_maps=async()=>(%s);" % earth)
    page.route("**/*", lambda route: route.fulfill(body=root_html, content_type="text/html") if route.request.url == "http://hud.test/"
               else route.abort() if route.request.url.startswith("http") else route.continue_())
    page.goto("http://hud.test/")
    page.evaluate("dispatchEvent(new Event('pywebviewready'))")
    page.wait_for_function("!!window.HUD")
    return browser, page, errors


def one_state(name, t, now):
    """30 s of one state with everything that happens in it: (the feed, the signals, the PC's readings)."""
    feed, _, live = scene(0.0, now)
    signal = {"mic": 0.0, "voice": 0.0, "state": "", "steps": 0, "ok": 0, "fail": 0, "stops": 0}
    speech = lambda: max(0.0, min(1.0, 0.45 + 0.35 * math.sin(t * 11) + 0.25 * math.sin(t * 27 + 1)) * (0.2 if math.sin(t * 2.1) < -0.6 else 1.0))
    if name == "full-run":  # wake, think, act, answer, interrupt
        if 3 <= t < 8:
            feed.update(state="listening", heard=ASK[:max(0, int((t - 3.4) * 16))])
            signal["mic"] = speech() if 3.4 < t < 7.4 else 0.0
        if t >= 8:
            feed["heard"] = ASK
        if 8 <= t < 11:
            feed["state"] = "thinking"
        if 11 <= t < 19:
            feed.update(state="acting", target=[1800, 200])
        if 11 <= t < 19:
            feed["steps"] = [{"text": x, "state": "done" if t > 13 + i * 1.6 else "running"} for i, x in enumerate(STEPS) if t > 11 + i * 1.6]
            signal["steps"] = len(feed["steps"])
        signal["ok"] = sum(t > 13 + i * 1.6 for i in range(len(STEPS)))
        if 19 <= t < 25:
            feed.update(state="speaking", answer=ANSWER)
            signal["voice"] = speech()
        if t >= 25:
            signal["stops"] = 1
            feed.update(state="listening", answer="", heard="Stop. What about tomorrow?" if t > 26 else "")
            signal["mic"] = speech() if 26 < t < 28.5 else 0.0
    elif name != "idle":
        feed.update(state=name, heard=ASK)
        if name == "listening":
            signal["mic"] = speech() if t % 8 > 1.5 else 0.0
        if name == "speaking":
            feed["answer"] = ANSWER
            signal["voice"] = speech()
        if name == "acting":
            n = min(len(STEPS), 1 + int(t / 6))
            feed.update(target=[1800, 200] if 6 < t < 20 else None,
                        steps=[{"text": x, "state": "done" if i < n - 1 else "running"} for i, x in enumerate(STEPS[:n])])
            signal.update(steps=n, ok=n - 1, fail=1 if t >= 25 else 0)
        if name == "waiting":
            feed["heard"] = "Delete the old report"
    else:  # idle: rest, a success, a failure, then away and back
        signal.update(ok=1 if t >= 8 else 0, fail=1 if t >= 12 else 0)
        feed["input_idle"] = 301 + t if 18 <= t < 25 else 0
    signal["state"] = feed["state"]
    return feed, signal, live


STEP = """([feed,voice,live,ms,now,question])=>{
 window.FAKE_LIVE=live;LIVE=live;HUD.clock(()=>now);HUD.hear(voice);
 if(feed){HUD.paint(feed);const w=feed.state==='waiting';document.getElementById('yn').style.display=w?'flex':'none';document.getElementById('question').textContent=w?question:''}
 HUD.frame(ms/1000);
 for(const a of document.getAnimations()){a.pause();a.currentTime=(a.currentTime||0)+ms}}"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out", nargs="?", default="hud.mp4")
    ap.add_argument("--stills", help="save pictures into this folder instead of a video")
    ap.add_argument("--clips", help="save one 30 s clip for each state, and a full run, into this folder")
    ap.add_argument("--only", help="with --clips: just this one")
    args = ap.parse_args()
    from playwright.sync_api import sync_playwright

    from jarvis import appwindow

    if args.clips:
        Path(args.clips).mkdir(parents=True, exist_ok=True)
        names = [args.only] if args.only else STATES
        with sync_playwright() as p:
            html, errors = appwindow.page(), []
            for name in names:
                errors += record(p, html, lambda t, now, name=name: one_state(name, t, now), CLIP, str(Path(args.clips) / f"hud-{name}.mp4"))
    else:
        def story(t, now):
            feed, voice, live = scene(t, now)
            done = sum(x["state"] == "done" for x in feed["steps"])
            return feed, {**voice, "state": feed["state"], "steps": len(feed["steps"]), "ok": done, "fail": 0, "stops": 0}, live
        stills = {2.5: "idle", 6.5: "listening", 9.8: "thinking", 16.5: "acting", 23: "speaking", 32: "panels", 35: "waiting"}
        with sync_playwright() as p:
            errors = record(p, appwindow.page(), story, LENGTH, None if args.stills else args.out, args.stills, stills)
    if errors:
        print("The page reported errors:", *errors[:10], sep="\n  ")
        return 1
    return 0


def record(p, html, what, length, out, folder=None, stills=None):
    """Play `what` into the real page, one frame at a time: a video at `out`, or a few pictures in `folder`."""
    random.seed(1)
    browser, page, errors = open_page(p, html)
    video = None
    if folder:
        Path(folder).mkdir(parents=True, exist_ok=True)
    if out:
        video = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "image2pipe", "-framerate", str(FPS), "-i", "-",
                                  "-c:v", "libx264", "-preset", "slow", "-crf", "24", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out], stdin=subprocess.PIPE)
    start, began = 1_800_000_000.0, time.monotonic()
    for frame in range(int(length * FPS)):
        t = frame / FPS
        feed, voice, live = what(t, start + t)
        page.evaluate(STEP, [feed if frame % 3 == 0 else None, voice, live, 1000 / FPS, (start + t) * 1000, "Delete the old report? Say yes or no."])
        wanted = next((name for at, name in (stills or {}).items() if frame == int(at * FPS)), None)
        if video:
            video.stdin.write(page.screenshot(type="jpeg", quality=88))
        elif wanted:
            page.screenshot(path=str(Path(folder) / f"{wanted}.png"))
    browser.close()
    if video:
        video.stdin.close()
        if video.wait():
            errors.append(f"ffmpeg failed on {out}")
    print(f"{out or folder} done in {time.monotonic() - began:.0f} s")
    return errors


if __name__ == "__main__":
    sys.exit(main())
