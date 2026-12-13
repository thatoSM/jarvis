"""StudyStash notes tool (first guess: simple notes grouped by subject).
Stored in the same SQLite file as the rest of Jarvis's memory."""
from .. import memory


def add_note(subject: str, text: str) -> str:
    """Save a study note under a subject or tag, e.g. subject='physics', text='F = m * a'."""
    with memory.db():
        memory.db().execute(
            "INSERT INTO notes (subject, text, created) VALUES (?, ?, ?)",
            (subject.strip().lower(), text.strip(), memory._now()),
        )
    return f"Note saved under '{subject.strip().lower()}'."


def _format(rows) -> str:
    if not rows:
        return "No notes found."
    return "\n".join(f"#{i} [{subject}] {created}: {text}" for i, subject, text, created in rows)


def list_notes(subject: str = "") -> str:
    """List the 10 newest study notes, optionally only those under one subject."""
    rows = memory.db().execute(
        "SELECT id, subject, text, created FROM notes WHERE subject LIKE ? ESCAPE '\\' "
        "ORDER BY id DESC LIMIT 10",
        (memory.like(subject),),
    ).fetchall()
    return _format(rows)


def search_notes(query: str) -> str:
    """Search study notes by a word in the note text or subject. Returns the 10 newest matches."""
    rows = memory.db().execute(
        "SELECT id, subject, text, created FROM notes "
        "WHERE text LIKE ? ESCAPE '\\' OR subject LIKE ? ESCAPE '\\' ORDER BY id DESC LIMIT 10",
        (memory.like(query), memory.like(query)),
    ).fetchall()
    return _format(rows)
