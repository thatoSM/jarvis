"""Follow-up window: after Jarvis finishes talking, the mic stays open for a few seconds so you can
ask the next thing without saying "hey jarvis" again. These helpers decide what to do with what was heard."""
import difflib
import re

from . import identity

END_PHRASES = {
    "thats all", "that is all", "that will be all", "thats it", "thanks", "thank you", "cheers",
    "stop listening", "nothing else", "no thanks", "never mind", "nevermind", "goodbye", "bye",
}


def words(text):
    return re.sub(r"[^a-z0-9' ]+", " ", text.lower().replace("’", "'")).replace("'", "").split()


def is_end_phrase(text):
    """"That's all", "thanks Jarvis", "stop listening"... (whole sentence, so "thanks, what time is it" is NOT an end)."""
    return " ".join(w for w in words(text) if w != "jarvis") in END_PHRASES


def looks_like_echo(heard, said):
    """True when the "request" is mostly words Jarvis just said: his own tail coming back into the mic.
    WHY: right after he stops the room still rings, and Whisper turns that into a phrase from his last sentence."""
    heard_words, said_words = words(heard), set(words(said))
    if len(heard_words) < 2:
        return False
    return sum(w in said_words for w in heard_words) / len(heard_words) >= 0.8


_WAKE_PREFIX = re.compile(r"^\s*(?:(?:hey|hi|ok|okay|hello)[\s,]+)?(?:jarvis|jarvas|service|jervis|javis|(?<=hey )chavis)\b[\s,.!?:;-]*", re.I)


def strip_wake(text):
    """Remove a leading "hey jarvis" from what Whisper heard. Returns (rest, had_wake_word).
    WHY: inside the follow-up window there is no wake detector, so "hey jarvis" is heard as an ordinary request;
    without this it was answered as a question ("Yes?") and the real request needed a second try."""
    match = _WAKE_PREFIX.match(text)
    if not match:
        return text.strip(), False
    return text[match.end():].strip(), True


def peak_level(audio, frame=512):
    """Loudest 32 ms moment of a recording (RMS, 0-1). Your voice on this mic is 0.005-0.02; room noise and his
    fading echo stay under 0.003."""
    import numpy as np
    audio = np.asarray(audio, dtype=np.float32)
    n = len(audio) // frame
    if n == 0:
        return float(np.sqrt(np.mean(audio ** 2))) if len(audio) else 0.0
    return float(np.sqrt((audio[:n * frame].reshape(n, frame) ** 2).mean(axis=1)).max())


_JARVIS = re.compile(r"\b(?:jarvis|jarvas|jervis|javis)\b|\bhey[\s,]+chavis\b", re.I)


def from_name(text):
    """`text` from "(hey) jarvis" on. WHY: words said before the name are private and are never written down."""
    match = _JARVIS.search(text or "")
    if not match:
        return ""
    hey = re.search(r"\b(?:hey|hi|ok|okay|hello)[\s,.!?]*$", text[:match.start()], re.I)
    return text[hey.start() if hey else match.start():]


def mentions_wake(text):
    """True when Whisper wrote "jarvis" (or a near spelling) anywhere in a short phrase: the second way to wake him."""
    return bool(_JARVIS.search(text or ""))


_HEY_NAME = re.compile(r"^\s*(?:(?:ok|okay)[\s,.!?]+)?hey[\s,]+([a-z]+)[\s,.!?]*$", re.I)
NEAR_SECONDS = 15.0


def near_name(text):
    """The name in a short "hey <name>" phrase when it sounds close to Jarvis (James, Charles), else None."""
    m = _HEY_NAME.match(text or "")
    if not m:
        return None
    name = m.group(1).lower()
    if identity.is_custom():
        return name if difflib.SequenceMatcher(None, name, identity.name().lower()).ratio() >= 0.6 else None
    alike = difflib.SequenceMatcher(None, name, "jarvis").ratio()
    return name if alike >= 0.6 or (name.startswith(("j", "ch")) and alike >= 0.4) else None
