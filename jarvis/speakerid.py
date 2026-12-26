"""Speaker lock: Jarvis answers only YOUR voice. TV, other people and music are dropped before Whisper or Gemini sees them.

How it works (all on your PC, nothing is uploaded):
  1. `.\\run.ps1 -Mode enrol` records you saying a few sentences. Each one becomes a "voiceprint": 256 numbers made by a small
     neural network (WeSpeaker ResNet34, 26 MB, run with sherpa-onnx: no PyTorch) that describe HOW a voice sounds, not what it says.
  2. Every request later gets the same treatment. The cosine similarity between its voiceprint and yours (1 = same voice,
     0 = unrelated) must reach the threshold, or the request is dropped.
Your mic is quiet (peak about 0.01), so the audio is cut down to its voiced parts and lifted to a standard loudness first:
the network should compare voices, not volume."""
import csv
import time
import urllib.request
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import config, health

RATE = 16000
FRAME = 512  # 32 ms
TARGET_RMS = 0.1  # voiced audio is lifted to this loudness before the network sees it


def voiced_only(audio, floor=0.0015):
    """(voiced audio, seconds of it). A frame is voiced when it is louder than `floor` and than 15% of the loudest one.
    WHY relative: a quiet mic and a loud one both have their own speech level, and room noise sits far below it."""
    x = np.asarray(audio, dtype=np.float32).reshape(-1)
    n = len(x) // FRAME
    if n == 0:
        return x[:0], 0.0
    frames = x[:n * FRAME].reshape(n, FRAME)
    rms = np.sqrt((frames ** 2).mean(axis=1))
    keep = rms >= max(floor, 0.15 * rms.max())
    out = frames[keep].reshape(-1)
    return out, len(out) / RATE


def normalise(audio):
    """Lift voiced audio to a standard loudness (a quiet mic must not look like a different voice)."""
    x = np.asarray(audio, dtype=np.float32).reshape(-1)
    rms = float(np.sqrt(np.mean(x ** 2))) if len(x) else 0.0
    if rms < 1e-6:
        return x
    return np.clip(x * (TARGET_RMS / rms), -1.0, 1.0)


# ---------------------------------------------------------------- the model
def ensure_model(path=None, url=None, log=print):
    """Download the 26 MB speaker model once. Returns its path."""
    path = Path(path or config.SPEAKER_MODEL)
    if path.exists() and path.stat().st_size > 20_000_000:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    log(f"Downloading the speaker model (26 MB, once) to {path}")
    tmp = path.with_suffix(".part")
    urllib.request.urlretrieve(url or config.SPEAKER_MODEL_URL, tmp)
    if tmp.stat().st_size < 20_000_000:
        tmp.unlink()
        raise RuntimeError("the speaker model download was incomplete; check the internet and try again")
    tmp.replace(path)
    return path


class Embedder:
    """Audio (16 kHz float) -> a unit-length voiceprint, or None when there is too little speech to tell."""

    def __init__(self, model_path=None):
        import sherpa_onnx
        cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(ensure_model(model_path)), num_threads=2, provider="cpu")
        self._ex = sherpa_onnx.SpeakerEmbeddingExtractor(cfg)

    def embed(self, audio):
        voiced, seconds = voiced_only(audio)
        if seconds < config.SPEAKER_MIN_SPEECH:
            return None
        stream = self._ex.create_stream()
        stream.accept_waveform(sample_rate=RATE, waveform=normalise(voiced))
        stream.input_finished()
        vec = np.asarray(self._ex.compute(stream), dtype=np.float32)
        norm = float(np.linalg.norm(vec))
        return vec / norm if norm > 0 else None


# ---------------------------------------------------------------- your voiceprint
@dataclass
class Verdict:
    ok: bool
    score: float = 0.0
    voiced: float = 0.0  # seconds of speech that were compared
    reason: str = ""  # why not ok: "too_short" | "not_you"

    def __bool__(self):
        return self.ok


def choose_threshold(embeddings):
    """From the enrolment clips: compare each with all the others (leave-one-out). Your own voice scores around the
    median of those numbers; the threshold sits at 75% of that, kept between 0.40 and 0.55 (below 0.40 other voices start to pass)."""
    if len(embeddings) < 3:
        return 0.45
    scores = []
    for i, e in enumerate(embeddings):
        others = np.delete(embeddings, i, axis=0)
        scores.append(float(np.max(others @ e)))
    return float(min(0.55, max(0.40, 0.75 * float(np.median(scores)))))


def save_voiceprint(embeddings, path=None, threshold=None):
    path = Path(path or config.SPEAKER_PRINT)
    path.parent.mkdir(parents=True, exist_ok=True)
    emb = np.asarray(embeddings, dtype=np.float32)
    np.savez(path, embeddings=emb, threshold=np.float32(threshold if threshold is not None else choose_threshold(emb)))
    return path


def load_voiceprint(path=None):
    """(embeddings, threshold) or None when you have not enrolled."""
    path = Path(path or config.SPEAKER_PRINT)
    if not path.exists():
        return None
    try:
        data = np.load(path)
        return np.asarray(data["embeddings"], dtype=np.float32), float(data["threshold"])
    except Exception as err:  # half-written or damaged: say how to fix it instead of crashing at start-up
        kept = health.set_aside(path)
        print(f"Speaker lock: your voiceprint file was damaged ({type(err).__name__}). It is kept as {kept.name}; run .\\run.ps1 -Mode enrol again.")
        return None


class Verifier:
    def __init__(self, embedder, embeddings, threshold, log_path=None, clock=time.time):
        self.embedder, self.clock = embedder, clock
        self.embeddings = np.asarray(embeddings, dtype=np.float32)
        self.threshold = config.SPEAKER_THRESHOLD or threshold
        self.log_path = Path(log_path) if log_path else config.SPEAKER_SCORE_LOG

    def check(self, audio, where=""):
        """Is this you? `where` ("request", "follow-up", "confirm", "live") only goes in the score log."""
        voiced = voiced_only(audio)[1]
        if config.SPEAKER_MIN_SPEECH <= voiced < config.SPEAKER_JUDGE_MIN and where != "confirm":  # a yes/no to a risky question is always judged
            # WHY: "yes" / "no" are too short for a voiceprint (real scores 0.09-0.60 for the same voice): let them through
            verdict = Verdict(True, 0.0, voiced, "short_unjudged")
            self._log(where, verdict, audio)
            return verdict
        vec = self.embedder.embed(audio)
        if vec is None:
            verdict = Verdict(False, 0.0, voiced, "too_short")
        else:
            score = float(np.max(self.embeddings @ vec))
            limit = self.threshold - (config.SPEAKER_SHORT_MARGIN if voiced < 1.0 else 0.0)
            verdict = Verdict(score >= limit, score, voiced, "" if score >= limit else "not_you")
        self._log(where, verdict, audio)
        return verdict

    def _log(self, where, v, audio=None):
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            new = not self.log_path.exists()
            with open(self.log_path, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["time", "where", "score", "voiced_seconds", "threshold", "accepted", "reason", "peak", "clipped_pct"])
                w.writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.clock())), where, f"{v.score:.3f}",
                            f"{v.voiced:.2f}", f"{self.threshold:.2f}", int(v.ok), v.reason,
                            f"{float(np.max(np.abs(audio))):.3f}" if audio is not None and len(audio) else "",
                            f"{float(np.mean(np.abs(audio) >= 0.99)) * 100:.1f}" if audio is not None and len(audio) else ""])
        except OSError:
            pass  # a log problem must never stop a conversation


# ---------------------------------------------------------------- the one shared verifier
_current = None
_loaded = False


def install(verifier):
    """Set (or clear, with None) the verifier everything uses. Tests and the human-like test call this."""
    global _current, _loaded
    _current, _loaded = verifier, True


def current(log=print):
    """The verifier, or None when the speaker lock is off or you have not enrolled. Loaded once, on first use."""
    global _current, _loaded
    if _loaded:
        return _current
    _loaded = True
    if not config.SPEAKER_VERIFY:
        return None
    print_ = load_voiceprint()
    if print_ is None:
        log("Speaker lock: OFF, nobody has enrolled. Run  .\\run.ps1 -Mode enrol  so only your voice is answered.")
        return None
    try:
        _current = Verifier(Embedder(), *print_)
        log(f"Speaker lock: ON ({len(print_[0])} voice samples, threshold {_current.threshold:.2f}). Other voices are ignored.")
    except Exception as err:  # missing package or model: keep working without the lock, but say so
        log(f"Speaker lock: OFF ({type(err).__name__}: {str(err)[:150]}). Run .\\setup.ps1 to install it.")
        _current = None
    return _current


def reset_for_tests():
    global _current, _loaded
    _current, _loaded = None, False


def _silent(item):
    return bytes(len(item)) if isinstance(item, bytes) else tuple(bytes(len(part)) for part in item)


# ---------------------------------------------------------------- the same lock for the live (streaming) path
class StreamGate:
    """Gemini Live hears the mic as a continuous stream, so there is no "request" to check afterwards. The gate sits in front of it:
    when someone starts talking it HOLDS the audio and asks the verifier after 1 s of speech. A yes lets it through at once.
    A no is not final yet: it holds on and asks again with 2 s, then 3 s (or the whole sentence, if it is shorter), because the
    voiceprint was made from whole sentences and one second of your own voice can score far below them. Only the last no
    sends silence of the same length for the rest of that utterance. An utterance ends after END_QUIET seconds of quiet.
    Cost: your first words reach Gemini one to three seconds late.
    `feed(pcm_bytes, raw)` judges 16 kHz int16 audio and returns the list of chunks to send now: `raw` is the same sound as the
    microphone gave it, and then each chunk is (pcm, raw). Afterwards `yours` says
    whether those chunks are speech the lock confirmed as you (never true for rejected or unjudged audio)."""
    HOLD = 1.0
    HOLD_MAX = 3.0
    END_QUIET = 0.9
    GAP = 0.6  # no audio for this long (he was talking, the mic was muted): whatever was going on is over
    ROOM_SECONDS = 6.0  # the room's level is the quietest chunk of the last few seconds

    def __init__(self, verifier, clock=time.monotonic, voiced_rms=0.03, say=print):
        self.verifier, self.clock, self.voiced_rms, self.say = verifier, clock, voiced_rms, say
        self.state, self.buf, self.voiced_s, self.quiet_s = "idle", [], 0.0, 0.0
        self.next_check = self.HOLD
        self.room = deque([(0.032, 0.002)])  # (seconds, level) in the same lifted units as the audio
        self.room_s = 0.032
        self.last = None
        self.accepted = self.rejected = 0
        self.yours = False

    def _reset(self):
        self.state, self.buf, self.voiced_s, self.quiet_s = "idle", [], 0.0, 0.0
        self.next_check = self.HOLD

    def _is_voiced(self, rms, dur):
        """Louder than the room. WHY the quietest recent chunk: your mic is lifted up to 16x, so a quiet room's hiss alone can
        pass a fixed level, and it was then judged as your voice."""
        self.room.append((dur, rms))
        self.room_s += dur
        while self.room_s > self.ROOM_SECONDS and len(self.room) > 1:
            self.room_s -= self.room.popleft()[0]
        room = min(level for _, level in self.room)
        return rms >= min(max(self.voiced_rms, 3 * room), 0.08)  # never so high that normal speech counts as quiet

    def feed(self, pcm, raw=None):
        now = self.clock()
        if self.last is not None and now - self.last > self.GAP:
            self._reset()
        self.last = now
        x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        dur = len(x) / RATE
        rms = float(np.sqrt(np.mean(x ** 2))) if len(x) else 0.0
        voiced = self._is_voiced(rms, dur)
        item = pcm if raw is None else (pcm, raw)
        self.yours = False

        if self.state == "idle":
            if not voiced:
                return [item]
            self.state, self.buf, self.voiced_s, self.quiet_s = "hold", [item], dur, 0.0
            return []
        if self.state == "hold":
            self.buf.append(item)
            if voiced:
                self.voiced_s, self.quiet_s = self.voiced_s + dur, 0.0
            else:
                self.quiet_s += dur
            if self.voiced_s < self.next_check and self.quiet_s < self.END_QUIET:
                return []
            return self._decide()
        # pass / block: the decision for this utterance is made; wait for it to end
        self.quiet_s = 0.0 if voiced else self.quiet_s + dur
        self.yours = self.state == "pass"
        if self.quiet_s >= self.END_QUIET:
            self._reset()
            return [item]
        return [item] if self.state != "block" else [_silent(item)]

    def _decide(self):
        final = self.quiet_s >= self.END_QUIET or self.voiced_s >= self.HOLD_MAX
        audio = np.frombuffer(b"".join(h if isinstance(h, bytes) else h[0] for h in self.buf), dtype=np.int16).astype(np.float32) / 32768.0
        who = self.verifier.check(audio, "live" if final else "live-early")
        if not who.ok and not final:
            self.next_check += 1.0
            return []
        held, self.buf = self.buf, []
        if who.ok:
            # "unjudged": too short for a voiceprint ("yes"). Google hears it, but it is not proof that you spoke.
            self.state = "unjudged" if who.reason == "short_unjudged" else "pass"
            self.yours, self.accepted = self.state == "pass", self.accepted + 1
            return held
        self.state, self.rejected = "block", self.rejected + 1
        self.say(f"(live: ignored, not your voice: {who.reason}, score {who.score:.2f})")
        return [_silent(h) for h in held]
