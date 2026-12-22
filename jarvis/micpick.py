"""Pick the best microphone: `.\run.ps1 -Mode mic`.

Every input device is recorded at the same time for a few seconds while you speak. For each one we report the signal (your voice),
the noise (the room with nobody talking), their ratio, and how much of the sound is clipped. The best one is saved in
data\\mic.json and SharedMic uses it from then on. Nothing is changed in Windows: if the best mic is very quiet we only tell you
to raise the input volume (Settings > Sound > Input) and ask once; Jarvis never changes your volume himself."""
import json
import sys
import time

import numpy as np

from . import config
from .gain import AutoGain

RATE = 16000
CHOICE = config.DATA_DIR / "mic.json"
SECONDS = 5.0
MIN_SIGNAL = 0.02   # a voice quieter than this (peak, 0-1) needs a higher Windows input volume
MIN_SNR = 3.0       # voice at least this many times louder than the room


def measure(samples):
    """samples: float array -1..1. -> dict(signal, noise, snr, clipped, peak). noise = quietest 20% of 32 ms blocks, signal = loudest 5%."""
    x = np.asarray(samples, dtype=np.float32).reshape(-1)
    n = len(x) // 512
    if n < 5:
        return dict(signal=0.0, noise=0.0, snr=0.0, clipped=0.0, peak=0.0)
    rms = np.sqrt(np.mean(x[: n * 512].reshape(n, 512) ** 2, axis=1))
    noise = float(np.percentile(rms, 20))
    signal = float(np.percentile(rms, 95))
    peak = float(np.max(np.abs(x)))
    clipped = float(np.mean(np.abs(x) >= 0.99))
    return dict(signal=signal, noise=noise, snr=signal / max(noise, 1e-5), clipped=clipped, peak=peak)


def score(m):
    """Higher is better: a clear voice over a quiet room, with no clipping. A silent device (no signal) scores 0."""
    if m["signal"] < 0.001:
        return 0.0
    return m["snr"] * (1.0 - min(1.0, m["clipped"] * 20))


def best(results):
    """results: {name: measure-dict}. The name with the best score, or None when nothing heard anything."""
    ranked = sorted(results.items(), key=lambda kv: score(kv[1]), reverse=True)
    return ranked[0][0] if ranked and score(ranked[0][1]) > 0 else None


def saved_choice(path=None):
    try:
        return json.loads((path or CHOICE).read_text(encoding="utf-8")).get("name")
    except (OSError, ValueError):
        return None


def save_choice(name, path=None):
    path = path or CHOICE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"name": name}), encoding="utf-8")


def device_index(name=None):
    """sounddevice index of the chosen microphone (MIC_DEVICE in .env wins, then data\\mic.json), or None for the Windows default."""
    want = (config.MIC_DEVICE or saved_choice() or "").strip().lower() if name is None else name.lower()
    if not want:
        return None
    try:
        import sounddevice as sd
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0 and want in d["name"].lower():
                return i
    except Exception:
        pass
    return None


def input_devices():
    import sounddevice as sd
    seen, out = set(), []
    api_default = sd.query_hostapis(sd.default.hostapi)["name"] if sd.default.hostapi is not None else ""
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0 and d["name"] not in seen and sd.query_hostapis(d["hostapi"])["name"] == api_default:
            seen.add(d["name"])
            out.append((i, d["name"]))
    return real_devices(out)


def record_all(devices, seconds=SECONDS):
    """Open every device at once, record, return {name: samples}. A device that will not open is reported as such."""
    import sounddevice as sd
    chunks, streams, failed = {}, {}, {}
    for idx, name in devices:
        try:
            chunks[name] = []
            st = sd.InputStream(device=idx, samplerate=RATE, channels=1, dtype="float32", callback=lambda d, f, t, s, n=name: chunks[n].append(d.copy()))
            st.start()
            streams[name] = st
        except Exception as err:
            failed[name] = str(err)[:80]
    time.sleep(seconds)
    for st in streams.values():
        st.stop()
        st.close()
    return {n: (np.concatenate(c).reshape(-1) if c else np.zeros(0, dtype=np.float32)) for n, c in chunks.items() if n in streams}, failed


def after_gain(samples):
    """The recording as Jarvis hears it: through the same auto-gain the wake word and Live use."""
    pcm = np.clip(np.asarray(samples, dtype=np.float32).reshape(-1) * 32768, -32768, 32767).astype(np.int16)
    gain = AutoGain()
    out = [gain.apply(pcm[i:i + 1280]) for i in range(0, len(pcm), 1280)]
    return np.concatenate(out).astype(np.float32) / 32768 if out else np.zeros(0, dtype=np.float32)


def verdict(raw, gained):
    """"quiet" (a problem even after gain), "louder" (works, but could be louder) or "fine". raw / gained are measure() dicts."""
    if gained["signal"] < MIN_SIGNAL or gained["snr"] < MIN_SNR:
        return "quiet"
    return "louder" if raw["signal"] < MIN_SIGNAL else "fine"


def real_devices(devices):
    """Drop Windows' "Sound Mapper" style stand-ins when a real microphone is listed."""
    real = [d for d in devices if not d[1].lower().startswith(("microsoft sound mapper", "primary sound capture"))]
    return real or devices


def describe(m):
    return f"voice {m['signal']:.3f}, room noise {m['noise']:.4f}, voice/noise {m['snr']:.1f}x, clipped {m['clipped'] * 100:.1f}%"


def main(argv=None, say=print):
    try:
        devices = input_devices()
    except Exception as err:
        say(f"Could not list microphones: {err}")
        return 1
    if not devices:
        say("No microphone found. Plug one in, then run this again.")
        return 1
    say("Microphones found:")
    for _i, n in devices:
        say(f"  - {n}")
    say(f"\nWhen I say GO, read this aloud for {SECONDS:.0f} seconds, in your normal voice, a normal distance from the mic:")
    say('   "Hey Jarvis, what is the time, and please open the calculator."\n')
    time.sleep(2)
    say("GO ...")
    recorded, failed = record_all(devices)
    results = {n: measure(a) for n, a in recorded.items()}
    say("")
    for n, m in results.items():
        say(f"{n}: {describe(m)}")
    for n, why in failed.items():
        say(f"{n}: could not be opened ({why})")
    pick = best(results)
    if pick is None:
        say("\nNone of the microphones heard anything. Check that you are not on muted headphones or a privacy switch, then run again.")
        return 1
    m = results[pick]
    save_choice(pick)
    say(f"\nBest: {pick}. Saved in data\\mic.json: Jarvis uses it from now on (start him again). To force another, put MIC_DEVICE=part of its name in .env.")
    how = verdict(m, measure(after_gain(recorded[pick])))
    raise_it = "Settings > System > Sound > Input > your mic > volume 70-90, then run this again. I did NOT change your Windows volume."
    if how == "quiet":
        say(f"Your voice is too quiet there, even after my auto-gain. Raise it: {raise_it}")
    elif how == "louder":
        say(f"It works, but could be louder. Optional: {raise_it}")
    else:
        say("Your voice level is fine.")
    if m["clipped"] > 0.005:
        say("The mic clips (too loud): lower the Windows input volume a little.")
    return 0


def startup_report(mic_name=None, level=None):
    """One line for the start-up log: which microphone is used and how loud it is right now."""
    name = mic_name or config.MIC_DEVICE or saved_choice() or "Windows default microphone"
    return f"[mic] using: {name}" + (f" (level now {level:.3f})" if level is not None else "")


if __name__ == "__main__":
    sys.exit(main())
