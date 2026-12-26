""""On it." in the Live voice: read once by the Live line reader, kept on this PC, then played with no network wait."""
import re

from . import config, reader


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
