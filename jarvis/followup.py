"""Follow-up window: after Jarvis finishes talking, the mic stays open for a few seconds so you can
ask the next thing without saying "hey jarvis" again. These helpers decide what to do with what was heard."""
import re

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
