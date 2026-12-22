"""Sound helpers for the human-like tests: making "people" talk (Piper), making noise (maths only, no downloads),
and mixing. Everything is mono float32 at 16 kHz, the format the microphone code uses."""
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
from ..winproc import NO_WINDOW

RATE = 16000
# Several different people. Each is about 60 MB; they are only needed by this test and live in data/humantest/voices.
# (Jarvis's own voice, en_GB-alan-medium, is never used for the "people": they must sound different from him.)
PEOPLE_VOICES = ["en_US-lessac-medium", "en_US-ryan-medium", "en_GB-alba-medium", "en_US-amy-medium"]


def resample(x, factor):
    """Play the audio `factor` times faster. Pitch goes up by the same factor (like a tape): that is the pitch control."""
    if abs(factor - 1.0) < 1e-3 or len(x) < 2:
        return x
    n = int(len(x) / factor)
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)


def to_16k(samples, rate):
    x = np.asarray(samples, dtype=np.float32)
    if x.dtype.kind == "f" and np.abs(x).max(initial=0) > 1.5:
        x = x / 32768.0
    return resample(x, rate / RATE) if rate != RATE else x


def active_rms(x, floor=0.1):
    """Loudness of the talking parts only (pauses would otherwise make a clip look quiet)."""
    x = np.asarray(x, dtype=np.float32)
    if not len(x):
        return 0.0
    loud = x[np.abs(x) > floor * np.abs(x).max()]
    return float(np.sqrt(np.mean(loud ** 2))) if len(loud) else 0.0


def set_rms(x, target):
    """Scale so the talking parts have this loudness. Your real mic gives 0.005-0.009 for your voice."""
    current = active_rms(x)
    return (x * (target / current)).astype(np.float32) if current > 0 else x


def lowpass(x, cutoff):
    spectrum = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(len(x), 1 / RATE)
    spectrum[freqs > cutoff] = 0
    return np.fft.irfft(spectrum, len(x)).astype(np.float32)


def shaped_noise(seconds, rng, slope=0.0, lo=0.0, hi=RATE / 2):
    """Noise whose spectrum falls by `slope` (1 = pink) and is limited to lo..hi Hz. Unit loudness."""
    n = max(2, int(seconds * RATE))
    spectrum = rng.standard_normal(n // 2 + 1) + 1j * rng.standard_normal(n // 2 + 1)
    freqs = np.fft.rfftfreq(n, 1 / RATE)
    spectrum *= 1 / np.maximum(freqs, 20.0) ** (slope / 2)
    spectrum[(freqs < lo) | (freqs > hi)] = 0
    x = np.fft.irfft(spectrum, n).astype(np.float32)
    return x / (np.sqrt(np.mean(x ** 2)) + 1e-9)


def room_tone(seconds, rng, rms=0.0008):
    return shaped_noise(seconds, rng, slope=1.0, lo=30, hi=3000) * rms


def music(seconds, rng, rms=0.01):
    """Slow chords with harmonics, a soft beat and a little vibrato: stands in for a radio. No samples needed."""
    t = np.arange(int(seconds * RATE)) / RATE
    out = np.zeros_like(t)
    chord_len = float(rng.choice([1.5, 2.0, 3.0]))
    root = float(rng.choice([110.0, 130.8, 146.8, 164.8]))
    for i in range(int(seconds / chord_len) + 1):
        a, b = int(i * chord_len * RATE), min(len(t), int((i + 1) * chord_len * RATE))
        if a >= len(t):
            break
        seg = t[a:b]
        freqs = [root * 2 ** (k / 12) for k in rng.choice([[0, 4, 7], [0, 3, 7], [0, 5, 9], [2, 7, 11]])]
        env = np.minimum(1, (seg - seg[0]) * 8) * np.exp(-(seg - seg[0]) * 0.4)
        for f in freqs:
            vib = 1 + 0.003 * np.sin(2 * np.pi * 5.5 * seg)
            for h, amp in ((1, 1.0), (2, 0.5), (3, 0.3), (4, 0.15)):
                out[a:b] += amp * env * np.sin(2 * np.pi * f * h * seg * vib)
    beat = (np.sin(2 * np.pi * 2.0 * t) > 0.95) * np.exp(-((t * 2.0) % 1.0) * 30)
    out += 1.5 * beat * shaped_noise(seconds, rng, 0.5, 60, 400)[:len(t)]
    return (out / (np.sqrt(np.mean(out ** 2)) + 1e-9) * rms).astype(np.float32)


def kitchen(seconds, rng, rms=0.01):
    """Running water (band noise) with the odd plate clink and chopping thud."""
    n = int(seconds * RATE)
    out = 0.35 * shaped_noise(seconds, rng, 0.3, 800, 6000)[:n]
    for _ in range(max(1, int(seconds / 2.5))):  # clinks: short ringing bursts
        at, f = int(rng.uniform(0, max(1, n - 4000))), float(rng.uniform(2500, 5500))
        k = np.arange(min(4000, n - at))
        out[at:at + len(k)] += 1.5 * np.sin(2 * np.pi * f * k / RATE) * np.exp(-k / 350)
    for _ in range(max(1, int(seconds / 3))):  # thuds
        at = int(rng.uniform(0, max(1, n - 2500)))
        k = np.arange(min(2500, n - at))
        out[at:at + len(k)] += 2.0 * np.sin(2 * np.pi * 120 * k / RATE) * np.exp(-k / 300)
    return (out / (np.sqrt(np.mean(out ** 2)) + 1e-9) * rms).astype(np.float32)


def fan(seconds, rng, rms=0.01):
    """A desk fan or air conditioner: a low, steady rush with a motor hum."""
    n = int(seconds * RATE)
    x = shaped_noise(seconds, rng, 1.2, 40, 2500)[:n] + 0.15 * np.sin(2 * np.pi * 100 * np.arange(n) / RATE).astype(np.float32)
    return set_rms(x, rms)


def mix_into(base, clip, at_sample):
    """Add `clip` to `base` starting at `at_sample` (cut off at the end of base)."""
    end = min(len(base), at_sample + len(clip))
    if end > at_sample >= 0:
        base[at_sample:end] += clip[:end - at_sample]
    return base


def muffle(x, rng, snr_db=6.0, level=0.006):
    """Mumbled, half-heard speech: dark, smeared by a room, and noisy. Loud enough for a voice detector to call it speech
    (otherwise it is just silence, which is a much easier case)."""
    x = lowpass(x, 1400)
    x = np.convolve(x, np.exp(-np.arange(600) / 120.0) * rng.standard_normal(600), mode="same").astype(np.float32)
    x = set_rms(x, level)
    return x + shaped_noise(len(x) / RATE, rng, 0.8, 50, 4000)[:len(x)] * (level / 10 ** (snr_db / 20))


# ------------------------------------------------------------------ people (Piper)
class People:
    """Makes spoken clips with several Piper voices. Voices are downloaded once (about 60 MB each) into `folder`."""

    def __init__(self, folder, names=None, log=print, loader=None):
        self.folder, self.log, self.cache, self.voices = Path(folder), log, {}, {}
        self.names = list(names or PEOPLE_VOICES)
        self.loader = loader or self._load_piper

    def _load_piper(self, name):
        try:
            from piper_tts import PiperVoice
        except ImportError:
            from piper import PiperVoice
        model = self.folder / f"{name}.onnx"
        if not model.exists():
            self.folder.mkdir(parents=True, exist_ok=True)
            self.log(f"(downloading the voice {name}, about 60 MB, once)")
            for module in ("piper_tts.download_voices", "piper.download_voices"):
                done = subprocess.run([sys.executable, "-m", module, name, "--download-dir", str(self.folder)],
                                      capture_output=True, text=True, creationflags=NO_WINDOW)
                if done.returncode == 0 and model.exists():
                    break
            else:
                raise RuntimeError(f"could not download the voice {name}. Is the internet on?")
        return PiperVoice.load(model)

    def voice(self, name):
        if name not in self.voices:
            self.voices[name] = self.loader(name)
        return self.voices[name]

    def say(self, text, voice=None, speed=1.0, pitch=1.0):
        """`speed` 1.3 = talks 30% faster at the same pitch (Piper length_scale); `pitch` 1.2 = 20% higher (and a bit faster)."""
        voice = voice or self.names[0]
        key = (text, voice, round(speed, 2), round(pitch, 2))
        if key not in self.cache:
            v = self.voice(voice)
            try:
                from piper import SynthesisConfig
                chunks = list(v.synthesize(text, syn_config=SynthesisConfig(length_scale=1.0 / speed)))
                tempo_done = True
            except Exception:
                chunks, tempo_done = list(v.synthesize(text)), False
            audio = np.concatenate([to_16k(c.audio_int16_array, c.sample_rate) for c in chunks]) if chunks else np.zeros(1600, np.float32)
            if not tempo_done and speed != 1.0:
                audio = resample(audio, speed)  # fallback: changes the pitch too
            self.cache[key] = resample(audio, pitch)
        return self.cache[key]


def tv_talk(seconds, people, rng, phrases, voices=None):
    """People talking on a TV: phrases in several voices with gaps, a bit muffled, with a low murmur under them."""
    n = int(seconds * RATE)
    out = np.zeros(n, dtype=np.float32)
    voices = voices or people.names[1:] or people.names  # the first person is YOU: a TV never has your voice
    t = int(rng.uniform(0, 3) * RATE)
    while t < n:
        clip = people.say(str(rng.choice(phrases)), str(rng.choice(voices)), float(rng.uniform(0.9, 1.15)), float(rng.uniform(0.9, 1.1)))
        mix_into(out, lowpass(clip, 5000), t)
        t += len(clip) + int(rng.uniform(0.4, 4.0) * RATE)
    return out + 0.05 * shaped_noise(seconds, rng, 1.0, 100, 3000)[:n] * (active_rms(out) or 0.01)


def words(text):
    return re.findall(r"[a-z0-9']+", text.lower())


def wer(reference, heard):
    """Word error rate: 0 = perfect, 1 = every word wrong."""
    r, h = words(reference), words(heard)
    if not r:
        return 0.0 if not h else 1.0
    d = np.zeros((len(r) + 1, len(h) + 1), dtype=int)
    d[:, 0], d[0, :] = np.arange(len(r) + 1), np.arange(len(h) + 1)
    for i in range(1, len(r) + 1):
        for j in range(1, len(h) + 1):
            d[i, j] = min(d[i - 1, j] + 1, d[i, j - 1] + 1, d[i - 1, j - 1] + (r[i - 1] != h[j - 1]))
    return d[len(r), len(h)] / len(r)
