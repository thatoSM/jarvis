"""Words that may not be yours. A video in the room said "close that window" and a window was closed (2 January).

Nothing here is a list of words: it is your voice, your voice lock when you have enrolled, and how much was said."""
import re

from . import identity

LONG_SENTENCES, LONG_WORDS = 3, 30  # a request is a sentence or two. A programme talks on
RUN_ON = 45  # words, however they are punctuated


def long_talk(words: str) -> bool:
    """Much talk in which the assistant is never named."""
    text = (words or "").strip()
    said = re.findall(r"[\w']+", text)
    if {"jarvis", identity.name().lower()} & {w.lower() for w in said}:
        return False
    sentences = [s for s in re.split(r"[.!?]+(?:\s+|$)", text) if s.strip()]
    return len(said) >= RUN_ON or len(said) >= LONG_WORDS and len(sentences) >= LONG_SENTENCES
