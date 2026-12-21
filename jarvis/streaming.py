"""Cuts a reply that is still being written into sentences, so the voice can start early."""
import time

from . import stopflag

SENTENCE_ENDS = ".!?"


class Interrupted(Exception):
    """Raised from the on_sentence callback when the user talks over Jarvis: stops the reply being written."""


def pop_sentences(buffer: str):
    """Split off every finished sentence. Returns (sentences, unfinished rest)."""
    sentences, start = [], 0
    for i, ch in enumerate(buffer):
        # needs a space/newline after the mark, so "3.14" doesn't split
        if ch in SENTENCE_ENDS and i + 1 < len(buffer) and buffer[i + 1].isspace():
            sentences.append(buffer[start:i + 1].strip())
            start = i + 1
    return [s for s in sentences if s], buffer[start:]


class SentenceStreamer:
    """Feed it text pieces as they arrive. It calls on_sentence(sentence) for each finished sentence
    and records when the first token and the first sentence appeared (seconds since `start`)."""

    def __init__(self, on_sentence=None, timings=None, start=None):
        self.on_sentence = on_sentence
        self.timings = timings if timings is not None else {}
        self.start = start if start is not None else time.perf_counter()
        self.text, self.pending = "", ""

    def feed(self, piece: str) -> None:
        if stopflag.cancelled():
            raise Interrupted()  # you said stop (or gave a newer instruction): stop writing, whatever backend this is
        if not piece:
            return
        self.timings.setdefault("first_token", time.perf_counter() - self.start)
        self.text += piece
        done, self.pending = pop_sentences(self.pending + piece)
        for sentence in done:
            self._emit(sentence)

    def flush(self) -> None:
        if self.pending.strip():
            self._emit(self.pending.strip())
        self.pending = ""

    def _emit(self, sentence: str) -> None:
        self.timings.setdefault("first_sentence", time.perf_counter() - self.start)
        if self.on_sentence:
            self.on_sentence(sentence)
