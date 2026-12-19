"""Process-level setup that must happen before anything else: hide harmless library noise, and make sure
only one Jarvis runs at a time. Imports nothing heavy on purpose (it is loaded first)."""
import logging
import os
import sys
import warnings
from pathlib import Path

LOCK_PATH = Path(os.getenv("JARVIS_LOCK") or Path(__file__).resolve().parent.parent / "data" / "jarvis.lock")

# Warning texts that come from library internals (Kokoro/torch, huggingface_hub, onnxruntime) and that you cannot act on.
# Matched by message, never by "everything from torch", so a real warning about YOUR code or a real error still shows.
NOISY_WARNINGS = ("HF_TOKEN", "unauthenticated", "dropout", "weight_norm", "jit", "torch.jit", "pkg_resources")
NOISY_LOGGERS = ("huggingface_hub", "huggingface_hub.utils._http", "huggingface_hub.file_download", "transformers",
                 "httpx", "httpcore")


def quiet_startup(environ=None):
    """Silence startup chatter for every engine (Piper, Kokoro, Whisper, openWakeWord). Safe to call many times."""
    env = os.environ if environ is None else environ
    # setdefault: a value you put in .env or PowerShell wins
    for key, value in (("HF_HUB_DISABLE_TELEMETRY", "1"), ("HF_HUB_DISABLE_IMPLICIT_TOKEN", "1"),
                       ("HF_HUB_DISABLE_SYMLINKS_WARNING", "1"), ("DO_NOT_TRACK", "1"),
                       ("TOKENIZERS_PARALLELISM", "false"), ("ORT_LOGGING_LEVEL", "3"),
                       ("TF_CPP_MIN_LOG_LEVEL", "3")):
        env.setdefault(key, value)
    for text in NOISY_WARNINGS:
        warnings.filterwarnings("ignore", message=f".*{text}.*")
    for name in NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.ERROR)  # errors still show


class AlreadyRunning(Exception):
    pass


def _lock_file(handle):
    """Take an exclusive lock on byte 0 of the file, or raise OSError if another process holds it."""
    if sys.platform == "win32":
        import msvcrt
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


def single_instance(path=None):
    """Hold an OS-level file lock for as long as this process lives. WHY a file lock and not a pid file or a port:
    the operating system drops the lock the moment the process ends, even if it crashed or was killed from Task
    Manager, so a leftover lock can never block the next start. Returns the open file (keep it referenced).
    Raises AlreadyRunning if another Jarvis holds the lock."""
    path = Path(path or LOCK_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT, 0o644), "r+b")  # not append mode: we write at a fixed offset
    try:
        _lock_file(handle)
    except OSError:
        other = ""
        try:
            handle.seek(16)  # the pid lives past the locked byte, because Windows refuses to read locked bytes
            other = handle.read(16).split(b"\0")[0].decode(errors="ignore").strip()
        except OSError:
            pass
        handle.close()
        raise AlreadyRunning(other) from None
    handle.seek(16)
    handle.truncate(16)
    handle.write(str(os.getpid()).encode().ljust(16, b"\0"))
    handle.flush()
    return handle


def lock_holder(path=None):
    """Who holds this lock right now? Returns the process id (as text, "" if unknown) or None when nobody does.
    Used by autostart to tell "already running" from "free" and to find the process to stop."""
    try:
        single_instance(path).close()  # we got it, so nobody else had it; closing hands it straight back
        return None
    except AlreadyRunning as other:
        return str(other)


def exit_if_already_running(path=None):
    """What main() calls: the second Jarvis prints one clear warning and stops."""
    try:
        return single_instance(path)
    except AlreadyRunning as other:
        who = f" (process id {other})" if str(other) else ""
        sys.exit("Jarvis is already running" + who + ": another PowerShell window, or a leftover python.exe in Task Manager.\n"
                 "Close it first, or two voices will answer at once. This copy is stopping.")
