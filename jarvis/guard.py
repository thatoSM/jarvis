"""Decides whether a Whisper transcript is trustworthy enough to send to the LLM.

Whisper is known to "hear" words in silence, noise and TV audio: "Thank you for watching", "Subtitles by...", a lone "you".
Sending those to the LLM makes Jarvis answer things nobody said, and a misheard action could run something. So every
transcript passes judge() first. Three outcomes (Heard.reason):
  ok          -> send it on
  unclear     -> real speech, but Whisper is not sure what it was: Jarvis asks "Sorry, say that again?"
  anything else (empty, too_short, too_quiet, hallucination) -> drop it silently, as if nothing was said
Pure functions, no audio or model needed, so the rules are unit-tested with fixtures (tests/test_guard.py)."""
import re
from dataclasses import dataclass

from . import config

# Phrases Whisper invents from silence/noise (mostly YouTube captions it was trained on). Matched against the whole
# utterance (after removing punctuation), so a real sentence that merely contains "thank you" is not dropped.
HALLUCINATION_PHRASES = {
    "thank you", "thank you.", "thanks", "thanks for watching", "thank you for watching", "thank you so much for watching",
    "thank you very much", "thank you for listening", "thanks for listening", "please subscribe", "subscribe",
    "like and subscribe", "see you next time", "see you in the next video", "bye", "bye bye", "you", "you you",
    "the end", "so", "uh", "um", "hmm", "mm", "mhm", "oh", "ah",
}
# Fragments that are never a request, wherever they appear ("Subtitles by the Amara.org community").
HALLUCINATION_FRAGMENTS = (
    "subtitles by", "by the community", "titled by", "subtitles made by", "subtitled by", "captions by", "amara.org", "transcribed by", "translated by",
    "thank you for watching", "thanks for watching", "please subscribe", "like and subscribe", "www.", ".com",
    "copyright", "all rights reserved", "mbc", "[music]", "(music)", "[applause]", "♪",
)
SORRY = "Sorry, say that again?"


@dataclass
class Heard:
    text: str = ""
    ok: bool = False
    reason: str = "empty"  # ok | empty | too_short | too_quiet | hallucination | unclear
    confidence: float = 0.0  # mean avg_logprob of the kept segments (0 = unknown)

    @property
    def unclear(self):
        return self.reason == "unclear"


def _norm(text):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9' ]+", " ", (text or "").lower().replace("’", "'"))).strip()


def is_hallucination(text):
    """True for the known phantom phrases. Whole-utterance match for short filler, fragment match for caption credits."""
    plain = _norm(text)
    if not plain:
        return False
    if plain in HALLUCINATION_PHRASES:
        return True
    said = plain.split()
    for phrase in HALLUCINATION_PHRASES:  # "Thank you. Thank you. Thank you." is the same phantom three times
        once = _norm(phrase).split()
        if len(said) % len(once) == 0 and said == once * (len(said) // len(once)):
            return True
    low = (text or "").lower()
    return any(f in low for f in HALLUCINATION_FRAGMENTS)


def segment_ok(seg):
    """One Whisper segment: dict with text, avg_logprob, no_speech_prob, compression_ratio (missing = fine)."""
    if seg.get("no_speech_prob", 0.0) > config.NO_SPEECH_MAX and seg.get("avg_logprob", 0.0) < config.LOGPROB_MIN + 0.4:
        return False  # Whisper's own rule: "probably no speech AND not confident". Either alone drops real quiet speech
    if seg.get("avg_logprob", 0.0) < config.LOGPROB_MIN:
        return False
    if seg.get("compression_ratio", 0.0) > config.COMPRESSION_MAX:
        return False
    return True


def judge(segments, speech_seconds=None, peak_level=None):
    """segments: list of dicts from Whisper. speech_seconds: voiced audio left after Whisper's own voice filter.
    peak_level: loudest 32 ms of the recording (0-1). Returns Heard."""
    if peak_level is not None and peak_level < config.MIN_PEAK_LEVEL:
        return Heard(reason="too_quiet")
    if speech_seconds is not None and speech_seconds < config.MIN_SPEECH_SECONDS:
        return Heard(reason="too_short")
    texts = [s for s in segments if (s.get("text") or "").strip()]
    if not texts:
        return Heard(reason="empty")
    kept = [s for s in texts if segment_ok(s) and not is_hallucination(s["text"])]  # a caption credit next to real speech is cut out alone
    if not kept:
        # Voiced audio that Whisper itself is unsure about: worth one "say that again", not a guess.
        text = " ".join(s["text"].strip() for s in texts)
        if any(is_hallucination(s["text"]) for s in texts) and all(segment_ok(s) or is_hallucination(s["text"]) for s in texts):
            return Heard(text=text, reason="hallucination")  # only phantom phrases were heard
        return Heard(text=text, reason="hallucination" if is_hallucination(text) else "unclear")
    text = " ".join(s["text"].strip() for s in kept).strip()
    if is_hallucination(text):
        return Heard(text=text, reason="hallucination")
    conf = sum(s.get("avg_logprob", 0.0) for s in kept) / len(kept)
    return Heard(text=text, ok=True, reason="ok", confidence=conf)


def check_text(text):
    """For a transcriber that gives only text (tests, fakes): the phrase filter alone."""
    text = (text or "").strip()
    if not text:
        return Heard(reason="empty")
    if is_hallucination(text):
        return Heard(text=text, reason="hallucination")
    return Heard(text=text, ok=True, reason="ok")


def transcribe_checked(stt, audio):
    """Ask any transcriber for a Heard. Real Transcriber has transcribe_checked(); simple fakes only have transcribe()."""
    if hasattr(stt, "transcribe_checked"):
        return stt.transcribe_checked(audio)
    return check_text(stt.transcribe(audio))
