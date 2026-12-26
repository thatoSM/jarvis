"""Chess words: squares as they are written, and what a model may never say without Stockfish (jarvis/chesscoach.py)."""
import re

_SPOKEN = dict(zip("one two three four five six seven eight".split(), "12345678"))
PIECE = r"(?:knight|bishop|rook|queen|king|pawn)s?"
SQUARE = r"\b[a-h][1-8]\b"
_FILE_PAWN = r"\b[a-h] pawn\b"
_WRITTEN = r"\b(?:[nbrqk][a-h1-8]?x?|[a-h]x)[a-h][1-8]\b"  # "bxc3", "nf3": the hearing writes moves like this too
_CASTLE = r"\bcastl(?:e|es|ing)\b|\bo-o(?:-o)?\b"
_UNITS = r"\b[a-h] ?\d+ (?:minute|second|hour|percent|pm|am|rand|dollar)s?\b"


def normalise(text: str) -> str:
    """"Pawn on D four to d 5" -> "pawn on d4 to d5"; "night see three" -> "knight c3"."""
    text = (text or "").lower().replace("’", "'")
    for heard, meant in (("nite", "knight"), ("night", "knight"), ("horse", "knight")):
        text = re.sub(rf"\b{heard}\b", meant, text)
    for heard, meant in (("see", "c"), ("be", "b"), ("dee", "d"), ("gee", "g")):  # "see three" = c3
        text = re.sub(rf"\b{heard}(?=\s*(?:[1-8]|{'|'.join(_SPOKEN)})\b)", meant, text)
    for word, digit in _SPOKEN.items():
        text = re.sub(rf"(?<=\b[a-h])[\s-]*{word}\b", digit, text)
    text = re.sub(r"\b([a-h])[\s-]+pawn", r"\1 pawn", text)
    return re.sub(r"\b([a-h])\s+([1-8])\b", r"\1\2", text)


def names_a_move(text: str) -> bool:
    """A square, a castle or "the d pawn" is in it."""
    t = normalise(text)
    if re.search(_UNITS, (text or "").lower()):
        return False
    return bool(re.search(SQUARE, t) or re.search(_WRITTEN, t) or re.search(_FILE_PAWN, t) or re.search(_CASTLE, t))


# ---------- what a model may never say ----------
_CLAIM = re.compile(r"\bstockfish\b|\b(?:brilliant|best|good|great|strong|solid|excellent) move\b|\bblunder\b|"
                    rf"\b{PIECE}\b[^.!?]{{0,30}}\b(?:to|takes|on) [a-h] ?[1-8]\b|\b[a-h] ?[1-8]\b[^.!?]{{0,30}}\b{PIECE}\b|"
                    r"\b[NBRQK][a-h]?x?[a-h][1-8]\b", re.I)


def model_claims(text: str) -> bool:
    """A sentence that names Stockfish, praises or suggests a move."""
    return bool(_CLAIM.search(text or ""))
