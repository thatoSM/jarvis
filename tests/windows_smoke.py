r"""Checks that the real libraries behave the way our code assumes. Run on Windows CI after setup.ps1:
    .\venv\Scripts\python.exe tests\windows_smoke.py
Needs the downloaded models but no microphone, speakers or GPU. Not named test_*, so
`unittest discover` skips it (it downloads big models)."""
import glob
import os
import sys
import traceback

os.environ.setdefault("GEMINI_API_KEY", "fake-key")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

FAILED = []
STATE = {}


def check(name, optional=False):
    """optional=True: a failure only prints WARN (the feature is opt-in and has a fallback), it does not fail CI."""
    def wrap(fn):
        try:
            result = fn()
            print(f"PASS {name}" + (f": {result}" if result else ""), flush=True)
        except Exception:
            if optional:
                print(f"WARN {name} (optional, not failing CI)\n{traceback.format_exc()}", flush=True)
                return fn
            FAILED.append(name)
            print(f"FAIL {name}\n{traceback.format_exc()}", flush=True)
        return fn
    return wrap


def to_16k(audio_int16, rate):
    """Plain linear resampling is good enough for a smoke test."""
    x = audio_int16.astype(np.float32) / 32768.0
    n = int(len(x) * 16000 / rate)
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)


@check("import every module")
def _():
    import importlib
    for mod in ("jarvis.main", "jarvis.audio", "jarvis.stt", "jarvis.tts", "jarvis.wake", "jarvis.brain"):
        importlib.import_module(mod)


@check("CUDA DLLs from the nvidia-* wheels are where stt.py looks")
def _():
    from jarvis import packs, stt
    if not packs.cuda_installed():
        return "skipped: not installed (the default install is online-only)"
    stt._add_nvidia_dll_dirs()
    found = {}
    for want in ("cublas64_12.dll", "cudnn64_9.dll"):
        for entry in os.environ["PATH"].split(os.pathsep):
            if os.path.isfile(os.path.join(entry, want)):
                found[want] = entry
                break
    assert len(found) == 2, f"missing DLLs, found only {found}"
    return ", ".join(found)


@check("Piper voice loads and synthesizes")
def _():
    from jarvis import voices
    from jarvis.tts import Speaker
    speaker = Speaker(voice=voices.load_piper(), engine="piper")  # the fallback voice, whatever TTS_ENGINE says
    chunks = list(speaker.voice.synthesize("Hello there. This is Jarvis, your assistant."))
    assert len(chunks) == 2, f"expected one chunk per sentence, got {len(chunks)}"
    audio = np.concatenate([c.audio_int16_array for c in chunks])
    rate = chunks[0].sample_rate
    assert audio.dtype == np.int16 and len(audio) > rate, "less than a second of audio"
    STATE["speech"] = to_16k(audio, rate)
    STATE["speaker"] = speaker
    return f"{len(audio) / rate:.1f}s at {rate} Hz"


@check("Kokoro (optional voice) loads, speaks British English at 24 kHz, and Speaker plays it", optional=True)
def _():
    from jarvis import voices
    from jarvis.tts import Speaker
    voice = voices.KokoroVoice()
    chunks = list(voice.synthesize("Good evening. Jarvis at your service."))
    audio = np.concatenate([c.audio_int16_array for c in chunks])
    assert chunks[0].sample_rate == 24000 and audio.dtype == np.int16, "wrong format"
    assert len(audio) > 24000 and int(np.abs(audio).max()) > 1000, "silent or under a second"
    speaker = Speaker(voice=voice, engine="kokoro")
    speaker.speak("Testing one two.")
    speaker.wait()  # no sound card on CI: sd errors are caught and printed, it must not hang
    return f"{len(audio) / 24000:.1f}s"


@check("Speaker.speak() and wait() do not hang without a sound card")
def _():
    speaker = STATE["speaker"]
    speaker.speak("Testing one two.")
    speaker.wait()


@check("Whisper transcribes Piper's speech")
def _():
    from jarvis.stt import Transcriber
    stt = Transcriber()
    text = stt.transcribe(STATE["speech"]).lower()
    assert "jarvis" in text or "hello" in text, f"heard {text!r}"
    return f"{stt.device}: {text!r}"


@check("Whisper returns nothing for silence")
def _():
    from jarvis.stt import Transcriber
    assert Transcriber().transcribe(np.zeros(16000 * 2, dtype=np.float32)) == ""


@check("Wake word model loads and scores audio")
def _():
    from jarvis.wake import WAKE_BLOCK, WakeListener
    listener = WakeListener()
    scores = listener.wake.predict(np.zeros(WAKE_BLOCK, dtype=np.int16))
    assert "hey_jarvis" in scores, f"score keys are {list(scores)}"
    assert 0.0 <= scores["hey_jarvis"] < 0.5
    STATE["listener"] = listener


@check("silero-vad tells speech from silence")
def _():
    from jarvis.wake import VAD_BLOCK
    vad = STATE["listener"].vad

    def best(audio):
        vad.reset()
        return max(float(vad.process(audio[i:i + VAD_BLOCK])) for i in range(0, len(audio) - VAD_BLOCK, VAD_BLOCK))

    speech, silence = best(STATE["speech"]), best(np.zeros(16000, dtype=np.float32))
    assert speech >= 0.5 > silence, f"speech {speech:.2f}, silence {silence:.2f}"
    return f"speech {speech:.2f}, silence {silence:.2f}"


@check("speaker lock: the real model gives a 256-number voiceprint, the same voice matches itself, and level does not matter")
def _():
    from jarvis import speakerid
    emb = speakerid.Embedder()
    speech = STATE["speech"]
    half = len(speech) // 2
    first, second = emb.embed(speech[:half]), emb.embed(speech[half:])
    assert first is not None and second is not None and first.shape == (256,)
    quiet = emb.embed(speech * 0.05)
    assert float(emb.embed(speech) @ quiet) > 0.97, "a quiet mic must give the same voiceprint"
    noise = emb.embed(np.random.default_rng(0).standard_normal(len(speech)).astype(np.float32) * 0.05)
    same = float(first @ second)
    assert same > float(first @ noise), (same, float(first @ noise))
    return f"same voice, two halves: {same:.2f}; voice vs noise: {float(first @ noise):.2f}"


@check("web_search reaches the internet (a block by DuckDuckGo only warns)")
def _():
    from jarvis.tools.search import web_search
    result = web_search("tallest mountain in Africa")
    assert isinstance(result, str) and result, "web_search must always return text"
    return "WARN " + result[:80] if result.startswith("Search failed") else f"{len(result.splitlines())} results"


@check("Windows OCR reads the words in a picture (offline screen reading)")
def _ocr():
    from jarvis import checkall, offlinescreen
    out = offlinescreen.ocr_jpeg(checkall.render_question("The quick brown fox jumps over the lazy dog", []))
    print("   OCR read:", out.strip()[:100])
    assert "quick" in out.lower() and "lazy" in out.lower(), "OCR did not read the test picture"


@check("live camera pictures cross from one program to another in memory")
def _():
    import subprocess
    from jarvis import camera
    frames = camera.FrameOut()
    try:
        frames.write(b"picture")
        code = "from jarvis import camera; print(camera.read_frame(30).decode())"
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        out = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True, timeout=60)
        assert out.stdout.strip() == "picture", (out.stdout, out.stderr[-500:])
    finally:
        frames.close()


@check("sounddevice and pynput import")
def _():
    import sounddevice as sd
    from pynput import keyboard
    assert keyboard.Key.f9
    return f"{len(sd.query_devices())} audio devices"


@check("dashboard really scans this Windows PC (apps, services, startup, disks, RAM, network, tools, git repos)")
def _():
    from jarvis.dashboard import checks, scanner
    snap = scanner.scan(ollama_url="http://127.0.0.1:9", ollama_model="x")
    assert not snap["errors"], snap["errors"]
    d = snap["data"]
    assert d["apps"]["count"] > 3, d["apps"]["count"]  # the runner has Git, Python and more installed
    assert d["services"]["count"] > 20 and d["services"]["running"] > 5, d["services"]["count"]
    assert "items" in d["startup"] and isinstance(d["startup"]["logon_tasks"], list)
    assert d["disks"]["items"] and d["memory"]["total"] > 0 and d["tools"]["python"]["version"]
    assert d["tools"]["git"]["installed"], d["tools"]["git"]
    assert d["repos"]["items"], "the checked-out jarvis folder is a git repo and should be found"
    assert d["repos"]["items"][0]["branch"] != "", d["repos"]["items"][0]
    text = checks.spoken_summary(snap)
    assert text.startswith("Quick system check."), text
    for topic in ("apps", "services", "startup", "disks", "memory", "network", "tools", "repos", "temperatures", "gpu"):
        assert checks.details(snap, topic, limit=3)
    return f"{d['apps']['count']} apps, {d['services']['count']} services, {len(d['startup']['items'])} startup items, {len(d['repos']['items'])} repos, {snap['seconds']} s"


@check("research search reaches the open web", optional=True)  # the internet's mood must not fail CI
def research_search():
    from jarvis import config, jobs
    was, config.UNDER_TEST = config.UNDER_TEST, False
    try:
        hits = jobs.search("are solar geysers worth it in South Africa")
    finally:
        config.UNDER_TEST = was
    sites = sorted({h[2].split("/")[2] for h in hits})
    assert len([s for s in sites if "wikipedia" not in s]) >= 3, [h[2] for h in hits][:8]
    return f"{len(hits)} results from {len(sites)} sites: {sites[:8]}"


if FAILED:
    print("\nFAILED: " + ", ".join(FAILED))
    sys.exit(1)
print("\nAll smoke checks passed.")
