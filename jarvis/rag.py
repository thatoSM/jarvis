"""Local notes search by meaning. Each note is turned into a vector by Ollama's embedding model
(nomic-embed-text) and stored in the same SQLite file, so it works with Wi-Fi off.
Everything here is best effort: if Ollama is not running, callers fall back to word search."""
import array
import math
import time

from . import memory, ollama_api

MIN_SCORE = 0.55  # cosine similarity below this is "not really about that"
TOP_K = 5
BUDGET = 1.8  # seconds for the whole meaning search: you are waiting for the answer

_SCHEMA = """
CREATE TABLE IF NOT EXISTS note_vectors (
    note_id INTEGER PRIMARY KEY, model TEXT NOT NULL, text TEXT NOT NULL, vector BLOB NOT NULL);
"""


def _model() -> str:
    from . import config
    return config.EMBED_MODEL


def _db():
    conn = memory.db()
    conn.executescript(_SCHEMA)
    return conn


def _pack(vector) -> bytes:
    return array.array("f", vector).tobytes()


def _unpack(blob: bytes) -> list[float]:
    values = array.array("f")
    values.frombytes(blob)
    return list(values)


def _cosine(a, b) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


def _note_text(subject: str, text: str) -> str:
    return f"{subject}: {text}"


def _embed(texts, deadline):
    if deadline is None:
        return ollama_api.embed(texts)
    left = min(BUDGET, deadline - time.monotonic())  # (t + 1.8) - t can come out a hair over 1.8, seen on Windows
    if left <= 0.1:
        raise ollama_api.OllamaUnavailable("the search by meaning took too long")
    return ollama_api.embed(texts, timeout=left)


def sync(deadline=None) -> int:
    """Embed notes that have no vector yet (or whose text/model changed) and drop vectors of deleted
    notes. Returns how many were embedded. Raises OllamaUnavailable if Ollama cannot be reached."""
    conn = _db()
    with conn:
        conn.execute("DELETE FROM note_vectors WHERE note_id NOT IN (SELECT id FROM notes)")
    todo = conn.execute(
        "SELECT n.id, n.subject, n.text FROM notes n LEFT JOIN note_vectors v ON v.note_id = n.id "
        "WHERE v.note_id IS NULL OR v.model != ? OR v.text != n.subject || ': ' || n.text", (_model(),)
    ).fetchall()
    for start in range(0, len(todo), 16):  # small batches keep each request short
        batch = todo[start:start + 16]
        texts = [_note_text(s, t) for _, s, t in batch]
        # nomic-embed-text was trained with these prefixes: documents and queries differ
        vectors = _embed(["search_document: " + t for t in texts], deadline)
        with conn:
            for (note_id, _, _), text, vector in zip(batch, texts, vectors):
                conn.execute("INSERT OR REPLACE INTO note_vectors VALUES (?, ?, ?, ?)",
                             (note_id, _model(), text, _pack(vector)))
    return len(todo)


def search(query: str, budget: float = BUDGET):
    """Notes closest in meaning to the query, as (id, subject, text, created) rows, best first.
    Raises OllamaUnavailable when the embedding model cannot be used."""
    deadline = time.monotonic() + budget
    try:
        sync(deadline)
        query_vector = _embed(["search_query: " + query], deadline)[0]
    except ollama_api.OllamaUnavailable:
        ollama_api.warm_embed()  # most likely the model was still loading
        raise
    scored = []
    for note_id, blob in _db().execute("SELECT note_id, vector FROM note_vectors WHERE model = ?", (_model(),)):
        score = _cosine(query_vector, _unpack(blob))
        if score >= MIN_SCORE:
            scored.append((score, note_id))
    scored.sort(reverse=True)
    rows = []
    for _, note_id in scored[:TOP_K]:
        row = memory.db().execute("SELECT id, subject, text, created FROM notes WHERE id = ?", (note_id,)).fetchone()
        if row:
            rows.append(row)
    return rows
