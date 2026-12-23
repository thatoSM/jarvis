"""StudyStash notes tool (first guess: simple notes grouped by subject).
Stored in the same SQLite file as the rest of Jarvis's memory."""
from .. import memory, ollama_api, rag
from .. import result as res
from ..confirm import destructive


def add_note(subject: str, text: str) -> str:
    """Save a study note under a subject or tag, e.g. subject='physics', text='F = m * a'."""
    with memory.db():
        new = memory.db().execute(
            "INSERT INTO notes (subject, text, created) VALUES (?, ?, ?)",
            (subject.strip().lower(), text.strip(), memory._now()),
        ).lastrowid
    row = memory.db().execute("SELECT text FROM notes WHERE id = ?", (new,)).fetchone()
    if row is None or row[0] != text.strip():  # "Saved." only when it can be read back
        return res.failed("Not saved: it is not in the database.", "not_saved", say="I could not save that note.")
    return res.ok(f"Note saved under '{subject.strip().lower()}'.", "written to the database", say="Note saved.")


def _format(rows) -> str:
    if not rows:
        return res.ok("No notes found.", "the notes database")
    return res.ok("\n".join(f"#{i} [{subject}] {created}: {text}" for i, subject, text, created in rows), "the notes database")


def list_notes(subject: str = "") -> str:
    """List the 10 newest study notes, optionally only those under one subject."""
    rows = memory.db().execute(
        "SELECT id, subject, text, created FROM notes WHERE subject LIKE ? ESCAPE '\\' "
        "ORDER BY id DESC LIMIT 10",
        (memory.like(subject),),
    ).fetchall()
    return _format(rows)


def _search_words(query: str):
    return memory.db().execute(
        "SELECT id, subject, text, created FROM notes "
        "WHERE text LIKE ? ESCAPE '\\' OR subject LIKE ? ESCAPE '\\' ORDER BY id DESC LIMIT 10",
        (memory.like(query), memory.like(query)),
    ).fetchall()


def search_notes(query: str) -> str:
    """Search study notes by a word or phrase in the note text or subject, and if none has it, by meaning (through Ollama)."""
    words = _search_words(query)
    if words:  # instant and exact: no need to ask the local model
        return _format(words)
    try:
        rows = rag.search(query)
    except ollama_api.OllamaUnavailable:
        return res.ok("No notes have those words. (The search by meaning was not available just now.)", "the words in your notes", say="No notes have those words.")
    if rows:
        return res.ok("(Matched by meaning, using the local model.)\n" + _format(rows), "the notes database")
    return _format(rows)


def _find_note(note_id: int):
    return memory.db().execute("SELECT subject, text FROM notes WHERE id = ?", (note_id,)).fetchone()


def _delete_precheck(note_id: int):
    if not _find_note(note_id):
        return res.failed(f"There is no note #{note_id}.", "not_found")


def _delete_question(note_id: int) -> str:
    subject, text = _find_note(note_id)
    return f"Delete note #{note_id} [{subject}]: {text}?"


@destructive(_delete_question, precheck=_delete_precheck)
def delete_note(note_id: int) -> str:
    """Delete one study note by its number (the #id shown by list_notes or search_notes)."""
    with memory.db():
        gone = memory.db().execute("DELETE FROM notes WHERE id = ?", (note_id,)).rowcount
    if not gone:
        return res.failed(f"Nothing deleted: there is no note #{note_id}.", "not_found", say="There is no note with that number.")
    return res.ok(f"Deleted note #{note_id}.", "removed from the database")
