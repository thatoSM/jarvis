"""The app's Privacy page: everything Jarvis keeps about you, where it is, and one click to delete each kind.
Only files on this PC are listed and removed. .env (your keys) is never read or touched here."""
import shutil
from pathlib import Path

from . import config, memory


def _data(*names):
    return [config.DATA_DIR / n for n in names]


def _root(*names):
    return [config.ROOT / n for n in names]


# key, title, what it holds, the files and folders (a * matches several)
def stores() -> list:
    return [
        ("memory", "Memory", "Things you asked him to remember, your notes and the chat history. Also removed from the daily backups.", [memory.DB_PATH]),
        ("corrections", "Corrections", "What you corrected, and the names and words he learned or you added.",
         _data("learned-corrections.jsonl", "corrections.json", "mistakes.jsonl", "test-cases.jsonl", "my-words.txt")),
        ("skills", "Skills and rules", "Your rules, routines, saved web steps, and the jobs you showed him with \"watch me\" (with their screenshots).",
         _data("my-rules.txt", "rules.json", "routines.json", "quiet.json", "browser-scripts.json", "skills.json", "skills")),
        ("logs", "Logs", "What you said, what he did and said, timings and errors.",
         _data("traces*.jsonl", "tool-calls.jsonl", "actions.jsonl", "why.jsonl", "agent-tasks.jsonl", "model-calls.jsonl", "conversation-decisions.jsonl",
               "interruptions.jsonl", "gemini-failures.csv", "speaker-scores.csv", "wake-triggers.csv", "pc-steps*.csv", "screen-times.csv",
               "live-local.csv", "live-stages.csv", "live-turns.csv", "selftest-latency.log", "failures", "hud.json", "hud-research.json", "app-samples.csv", "usage.json", "selfcheck.json")
         + _root("logs")),
        ("voice", "Your voice", "Your voiceprint and the recordings made to set it up or test it.", _data("voiceprint.npz", "enrol-audio", "hearme", "selfcheck-hey.wav")),
        ("wake", "Wake word", "Your recordings of the wake word and the room, the zip made for Kaggle, and the model trained from them. "
         "A copy you uploaded to Kaggle is not removed from there.", _data("wake-train", "wake-model")),
        ("clipboard", "Clipboard history", "The text you copied in the last day. Passwords and .env text are never kept.",
         _data("clipboard-history.jsonl")),
        ("plugins", "Plugins", "What your plugins saved (such as the shopping list) and which ones you turned on.", _data("plugin-data", "plugins.json")),
        ("research", "Research", "Reports from the jobs you asked for, any job still to finish, and your news watches with the headlines found.",
         _data("research", "jobs.json", "news.json")),
        ("browser", "His browser", "The separate Chrome or Edge he uses: history, cookies and the sites you signed in to.", _data("chrome-profile", "edge-profile")),
        ("camera", "Camera", "The one picture the camera panel shows. It is removed when the camera goes off.", _data("camera.jpg", "camera.json", "camera.live", "camera-stop")),
    ]


def _found(patterns):
    for p in patterns:
        if "*" in p.name:
            yield from p.parent.glob(p.name)
        elif p.exists():
            yield p


def _size(path: Path) -> int:
    try:
        if path.is_dir():
            return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
        return path.stat().st_size
    except OSError:
        return 0


def _human(n):
    if not n:
        return "nothing stored"
    return f"{n / 1024 ** 2:.1f} MB" if n >= 1024 ** 2 else f"{max(1, round(n / 1024))} KB"


def listing() -> list:
    out = []
    for key, title, what, patterns in stores():
        found = list(_found(patterns))
        if key == "memory":
            count = _memory_rows()
            size = f"{count} entries" if count else "nothing stored"
        else:
            size = _human(sum(_size(p) for p in found))
        where = sorted({str(p) for p in (found or patterns[:1])})
        out.append({"key": key, "title": title, "what": what, "size": size, "empty": size == "nothing stored",
                    "where": where if len(where) < 4 else [str(config.DATA_DIR), f"({len(where)} files and folders)"]})
    return out


def _memory_rows() -> int:
    if not Path(memory.DB_PATH).exists():
        return 0
    return sum(memory.db().execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("messages", "facts", "notes"))


def delete(key: str) -> str:
    """One kind, gone for good (and its backup copies). Returns what happened, to show on the page."""
    chosen = next((s for s in stores() if s[0] == key), None)
    if chosen is None:
        return "There is no such thing to delete."
    failed = []
    patterns = list(chosen[3])
    for day in (config.DATA_DIR / "backup").glob("20*"):
        patterns += [day / p.name for p in chosen[3]]  # a copy left behind would be put back by the self-repair
    if key == "memory":
        if Path(memory.DB_PATH).exists():
            with memory.db():  # rows, not the file: the running assistant has it open
                for table in ("messages", "facts", "notes"):
                    memory.db().execute(f"DELETE FROM {table}")
            memory.db().execute("VACUUM")  # or the words stay readable inside the file
        patterns = [p for p in patterns if p != memory.DB_PATH]
    if key == "camera":
        from . import camera
        camera.shutdown()
    for path in list(_found(patterns)):
        try:
            shutil.rmtree(path) if path.is_dir() else path.unlink()
        except OSError:
            failed.append(path.name)
    if failed:
        return f"Still in use, so not deleted: {', '.join(failed[:4])}. Quit Jarvis from the tray and press Delete again."
    return "Deleted."
