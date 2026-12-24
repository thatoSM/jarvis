"""Everything Jarvis prints also goes to logs\\jarvis.log (rotating: 1 MB, 3 old files kept), with keys and passwords blanked out.

WHY: a crash or a wrong answer is easier to explain with the log. The console and the tray log still work as before.
The log folder is in .gitignore: logs are never committed."""
import logging
import logging.handlers
import os
import re
import sys

from . import config, identity

LOG_PATH = config.ROOT / "logs" / "jarvis.log"
_SECRET_NAMES = ("GEMINI_API_KEY", "GROQ_API_KEY", "STUDYSTASH_PASSWORD", "STUDYSTASH_TOKEN", "STUDYSTASH_EMAIL")
_BEARER = re.compile(r"(?i)\bbearer\s+[0-9A-Za-z._~+/\-]+=*")
_PATTERNS = [
    re.compile(r"(?i)\b(api[_-]?key|password|passwd|secret|token|authorization)\b(\s*[=:]\s*|\s+bearer\s+)([^\s,;'\"]+)"),
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),           # a Google API key
    re.compile(r"\bgsk_[0-9A-Za-z]{20,}\b"),          # a Groq key
    re.compile(r"\beyJ[0-9A-Za-z_\-]{10,}\.[0-9A-Za-z_\-]{10,}\.[0-9A-Za-z_\-]*"),  # a JWT
]


def redact(text: str) -> str:
    """Blank out anything that looks like a key, token or password, and the exact values from .env."""
    for name in _SECRET_NAMES:
        value = os.getenv(name, "")
        if len(value) >= 6:
            text = text.replace(value, "[hidden]")
    text = _BEARER.sub("Bearer [hidden]", text)  # first: "Authorization: Bearer xyz" must lose xyz, not the word Bearer
    text = _PATTERNS[0].sub(lambda m: f"{m.group(1)}{m.group(2)}[hidden]", text)
    for p in _PATTERNS[1:]:
        text = p.sub("[hidden]", text)
    return text


class _Tee:
    def __init__(self, stream, logger, level):
        self._stream, self._logger, self._level, self._buf = stream, logger, level, ""

    def write(self, data):
        data = identity.show(data)
        if self._stream is not None:
            try:
                self._stream.write(data)
            except Exception:
                pass
        self._buf += data
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            if line.strip():
                self._logger.log(self._level, redact(line.rstrip()))
        return len(data)

    def flush(self):
        if self._stream is not None:
            try:
                self._stream.flush()
            except Exception:
                pass

    def __getattr__(self, name):  # isatty, encoding, fileno... behave like the real stream
        return getattr(self._stream, name)


def install(path=None):
    """Start copying stdout and stderr into the log. Safe to call twice. Returns the log path, or None if the file cannot be written."""
    if isinstance(sys.stdout, _Tee):
        return None
    path = path or LOG_PATH
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    except OSError:
        return None
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%d %H:%M:%S"))
    logger = logging.getLogger("jarvis.log")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    logger.handlers[:] = [handler]
    sys.stdout = _Tee(sys.stdout, logger, logging.INFO)
    sys.stderr = _Tee(sys.stderr, logger, logging.WARNING)
    return path
