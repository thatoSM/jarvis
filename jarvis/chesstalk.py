"""Which sentences are about a chess move. Words only: no board, no engine, no model.

Used by the coach (while it is on, these are its sentences), by the offer to turn it on (while it is off) and by the rule
that Gemini never judges a move itself (jarvis/checkpoint.py and the screen tools)."""
import re

_SPOKEN = dict(zip("one two three four five six seven eight".split(), "12345678"))
PIECE = r"(?:knight|bishop|rook|queen|king|pawn)s?"
SQUARE = r"\b[a-h][1-8]\b"
_FILE_PAWN = r"\b[a-h] pawn\b"
_WRITTEN = r"\b(?:[nbrqk][a-h1-8]?x?|[a-h]x)[a-h][1-8]\b"  # "bxc3", "nf3": the hearing writes moves like this too
_CASTLE = r"\bcastl(?:e|es|ing)\b|\bo-o(?:-o)?\b"
# these start something else: a sentence that opens a site or sets a timer is never a chess move
_OTHER = re.compile(r"^(?:(?:please|jarvis|hey|okay|ok|now|can you|could you)[\s,.!;:-]+)*(?:open|launch|go to|search|google|turn|switch|set|"
                    r"remind|remember|add|note|type|close|volume)\b", re.I)
_UNITS = r"\b[a-h] ?\d+ (?:minute|second|hour|percent|pm|am|rand|dollar)s?\b"
_ASKS = re.compile(r"\bbest move\b|\bmy move\b|\bgood or brilliant\b|\b(?:is|was) (?:that|this|it) (?:a )?(?:good|bad|brilliant|great|a blunder|a mistake)\b|"
                   r"\b(?:brilliant|blunder)\b|\bcoach me\b|\bshould i (?:take|push|castle|move|capture|trade)\b|\bstockfish\b", re.I)
_PIECE_MOVE = re.compile(rf"\b(?:push|move|moving|take|takes|capture|play|played|develop|trade|attack|defend|protect|hang|sacrifice)\w*\b.*\b{PIECE}\b|"
                         rf"\b{PIECE}\b.*\b(?:takes|to|okay|ok|good|safe|hanging|blocked|stuck|trapped|defended|attacked|pinned)\b", re.I)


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


def is_talk(text: str) -> bool:
    """Chess talk, read generously: only for use while the coach is on."""
    t = normalise(text)
    if _OTHER.search(t):
        return False
    return names_a_move(text) or bool(_ASKS.search(t) or _PIECE_MOVE.search(t))


def is_move_talk(text: str) -> bool:
    """Surely about judging a chess move. Read strictly: this is used while the coach is off."""
    t = normalise(text)
    if _OTHER.search(t):
        return False
    piece = re.search(rf"\b{PIECE}\b", t)
    return bool(re.search(r"\bbest move\b|\bgood or brilliant\b|\bcoach me\b|\bstockfish\b|\bbrilliant move\b|\bblunder\b", t)
                or (piece and names_a_move(text))
                or re.search(r"\bcastl\w* (?:king|queen) ?side\b", t)
                or (re.search(r"\bmy move\b|\bshould i take\b", t) and (piece or names_a_move(text))))


_COMMAND = re.compile(r"^(?:(?:please|jarvis|hey|okay|ok|so|and|now|no|yes|but|um+|uh+)[\s,.!;:-]+)*(?:open|launch|go to|search|google|turn|switch|set|remind|remember|"
                      r"add|note|type|close|volume|stop|pause|play|mute|scroll|start|show|read|tell|give|take a|delete|check|list|lock|cancel)\b", re.I)
_QUESTION = re.compile(r"^(?:(?:please|hey|okay|ok|so|and|now|no|yes|but|um+|uh+)[\s,.!;:-]+)*(?:what|who|where|when|why|how|which|is|are|am|can|could|will|would|do|does|did|"
                       r"should)\b|\bjarvis\b|\?\s*$", re.I)

# a follow-up or a complaint about what he just did ("You didn't close the tab", "Still.", "It's still open", "wrong one")
_FOLLOWUP = re.compile(r"^(?:(?:no|yes|okay|ok|hey|jarvis|so|and|but|um+|uh+)[\s,.!;:-]+)*(?:still\b|wait\b|again\b|undo\b|not that\b|"
                       r"(?:that|this|it)(?:'s| is| was)? (?:not\b|wrong|still\b)|(?:that|it) (?:didn'?t|did not|doesn'?t|does not|hasn'?t)\b)|"
                       r"\byou (?:didn'?t|did not|haven'?t|have not|never|missed|forgot)\b|\bstill (?:open|there|playing|on|running)\b|"
                       r"\bwrong (?:tab|one|window|app|song|video|thing)\b", re.I)


def is_for_him(text: str) -> bool:
    """While the coach is on: chess talk, a command, a clear question, or a follow-up or complaint. Anything else is you talking to yourself or someone."""
    t = (text or "").strip().replace("\u2019", "'")
    return bool(_FOLLOWUP.search(t) or is_talk(t) or _COMMAND.search(t) or _QUESTION.search(t)
                or re.fullmatch(r"(?i)\W*(?:yes|yeah|yep|no|nope|continue|carry on|that's all|thank you|thanks)\W*", t))


# ---------- what a model may never say ----------
_CLAIM = re.compile(r"\bstockfish\b|\b(?:brilliant|best|good|great|strong|solid|excellent) move\b|\bblunder\b|"
                    rf"\b{PIECE}\b[^.!?]{{0,30}}\b(?:to|takes|on) [a-h] ?[1-8]\b|\b[a-h] ?[1-8]\b[^.!?]{{0,30}}\b{PIECE}\b|"
                    r"\b[NBRQK][a-h]?x?[a-h][1-8]\b", re.I)


def model_claims(text: str) -> bool:
    """A model's sentence that names Stockfish, praises or suggests a move. Only Stockfish on this PC may do that."""
    return bool(_CLAIM.search(text or ""))
