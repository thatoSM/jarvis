"""A daily copy of your memory, rules and settings in data\\backup, and self-repair from it. .env is never copied.

At start-up (and once a day while he runs): a broken file is set aside (never deleted) and the newest good copy is put back;
then today's copy is made from the good files. The last 7 days are kept."""
import json
import shutil
import sqlite3
import threading
import time
from pathlib import Path

from . import config, health, memory

KEEP = 7
FILES = ("my-rules.txt", "rules.json", "routines.json", "muscle.json", "features.json", "corrections.json", "app.json", "mic.json", "captions.json")
DAY = "%Y-%m-%d"


def folder() -> Path:
    return config.DATA_DIR / "backup"


def files() -> list:
    """What is backed up: a fixed list, so .env can never slip in."""
    return [memory.DB_PATH] + [config.DATA_DIR / name for name in FILES]


def broken(path: Path) -> bool:
    try:
        if path.suffix == ".db":
            con = sqlite3.connect(path)
            try:
                return con.execute("PRAGMA quick_check").fetchone()[0] != "ok"
            finally:
                con.close()
        text = path.read_text(encoding="utf-8-sig")
        if path.suffix == ".json":
            json.loads(text)
        return not text.strip() or "\0" in text  # a power cut leaves empty files or zeros
    except sqlite3.OperationalError:
        return False  # busy or locked: the file itself is fine
    except (sqlite3.DatabaseError, ValueError):
        return True
    except OSError:
        return False


def days() -> list:
    """Backup folders, newest first."""
    try:
        return sorted((d for d in folder().iterdir() if d.is_dir() and d.name[:2] == "20"), reverse=True)
    except OSError:
        return []


def restore(path: Path, say=print) -> bool:
    """Put the newest good copy of a broken file back. The broken one is renamed, not deleted."""
    for day in days():
        copy = day / path.name
        if copy.exists() and not broken(copy):
            kept = health.set_aside(path)
            shutil.copy2(copy, path)
            say(f"(Your {path.name} was damaged: I restored the copy from {day.name}. The damaged one is kept as {kept.name}.)")
            return True
    return False


def run(say=print, today=None) -> list:
    """Repair, then copy. Returns the names copied. Never raises: a backup problem must not stop Jarvis."""
    done = []
    try:
        target = folder() / (today or time.strftime(DAY))
        for path in files():
            if not path.exists():
                continue
            if broken(path) and not restore(path, say):
                say(f"(Your {path.name} is damaged and I have no good copy of it.)")
                continue  # never back up a broken file over a good one
            copy = target / path.name
            if copy.exists():
                continue
            target.mkdir(parents=True, exist_ok=True)
            part = copy.with_name(copy.name + ".part")
            if path.suffix == ".db":  # sqlite's own copy: consistent even while he is writing
                source, out = sqlite3.connect(path), sqlite3.connect(part)
                try:
                    source.backup(out)
                finally:
                    source.close()
                    out.close()
            else:
                shutil.copy2(path, part)
            part.replace(copy)
            done.append(path.name)
        for old in days()[KEEP:]:
            shutil.rmtree(old, ignore_errors=True)
    except (OSError, sqlite3.Error) as err:
        say(f"(backup failed: {type(err).__name__}: {err})")
    return done


def start(say=print, every=3600.0) -> None:
    """Now, and then once an hour (a new day gets its copy without a restart)."""
    run(say)

    def loop():
        while True:
            time.sleep(every)
            run(say)
    threading.Thread(target=loop, daemon=True, name="backup").start()
