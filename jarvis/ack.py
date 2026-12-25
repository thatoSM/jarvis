""""On it." in the Live voice: read once by the Live line reader, kept on this PC, then played with no network wait."""
import re

from . import config, reader


# the chess coach's opening words: recorded once, so the verdict starts while the details are still being read
VERDICTS = ("Best", "Good", "Great", "Brilliant", "Inaccuracy", "Mistake", "Blunder", "Missed win", "Still winning")
_LEAD = re.compile(rf"({'|'.join(VERDICTS)})[.:]\s*(.*)", re.S)


class Line(str):
    """A line to speak that may carry more words for the captions."""
    caption = ""


def split_verdict(line):
    """("Mistake", "Rook to d1. Best is ...") from a chess verdict; ("", line) for any other line."""
    found = _LEAD.match(line)
    if not found:
        return "", line
    rest = found[2]
    return found[1], rest[:1].upper() + rest[1:]


def path(model, text=None):
    name = re.sub(r"[^A-Za-z0-9]+", "-", f"{config.LIVE_VOICE or 'default'}-{model}-{text or config.LIVE_ACK_TEXT}").strip("-")
    return config.DATA_DIR / f"ack-{name}.pcm"


def load(model, text=None) -> bytes:
    try:
        return path(model, text).read_bytes()
    except OSError:
        return b""


async def record(line_reader, model, say=print, text=None) -> bytes:
    heard = []
    line = f"{text}." if text else config.LIVE_ACK_TEXT
    try:
        await line_reader.read(line, heard.append, say)
    except reader.NotSaid as err:
        say(f"(live: could not record {line!r} in his voice: {err})")
        return b""
    clip = b"".join(heard)
    try:
        path(model, text).parent.mkdir(parents=True, exist_ok=True)
        path(model, text).write_bytes(clip)
    except OSError:
        pass  # it is recorded again next time
    return clip
