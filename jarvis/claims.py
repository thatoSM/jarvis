"""He may only say "saved", "noted", "updated", "removed" or "sent" when a tool that does that ran and worked.
The model's words are checked here against the tool record, never against what it says it did."""
import re

_KINDS = {"save": r"saved|noted|stored|recorded|remembered|added|updated", "remove": r"removed|deleted|erased|forgot(?:ten)?", "send": r"sent|emailed|messaged"}
# tools that can really do it; keyboard and mouse tools count because "save the file" is done with them
_PC = {"pc_click", "pc_press", "pc_type", "pc_type_window", "pc_use", "pc_tabs"}
_DOERS = {"save": _PC | {"remember_fact", "add_note"}, "remove": _PC | {"forget_fact", "delete_note", "clear_chat_history"}, "send": _PC}
_ALL = "|".join(_KINDS.values())
_CLAIM = re.compile(
    rf"\bI(?:'ve|'m| have| am)?(?:\s+(?!you\b)[\w,]+){{0,4}}?\s+(?P<a>{_ALL})\b"                      # I have securely saved
    rf"|(?:\byour\b[^.!?]{{0,40}}?|\b(?:it|that)\b)(?:'s| is| has been| have been)(?:\s+\w+){{0,2}}?\s+(?P<b>{_ALL})\b"  # your number is now updated
    rf"|^\W*(?:(?:ok|okay|done|sure|alright|got it)\W+)*(?P<c>saved|noted|updated|removed|deleted|sent)\b(?=\W*(?:$|,|thato|that|it\b))",  # "Noted."
    re.I)
_NOT = re.compile(r"\b(?:not|never|nothing|no)\b|n't\b|\b(?:should|shall|would|will|can|could|may) I\b|\bif\b", re.I)
_ASKS_WRITE = re.compile(r"\b(save|note|remember|update|remove|delete|forget|erase|send)\b", re.I)
_SENTENCES = re.compile(r"(?<=[.!?])\s+")
LINES = {"save": "I haven't saved anything: nothing was run. Say \"remember that\" and what to keep.",
         "remove": "I haven't removed anything: nothing was run.",
         "send": "I haven't sent anything: nothing was run."}


def _kind(verb):
    return next(k for k, v in _KINDS.items() if re.fullmatch(v, verb, re.I))


def unproven(req, text: str) -> str:
    """"" when the record backs every claim in `text`, else the kind of the first one it does not back."""
    ran = {name for name, r in (req.results if req is not None else ()) if r.status == "ok"}
    for sentence in _SENTENCES.split((text or "").strip()):
        match = _CLAIM.search(sentence)
        if not match or sentence.rstrip().endswith("?") or _NOT.search(sentence[:match.end()]):
            continue
        kind = _kind(match["a"] or match["b"] or match["c"])
        if not ran & _DOERS[kind]:
            return kind
    return ""


def honest(req, text: str) -> str:
    """`text` with each unproven claim sentence swapped for the truth (said once)."""
    if not unproven(req, text):
        return text
    kept, told = [], set()
    for sentence in _SENTENCES.split(text.strip()):
        kind = unproven(req, sentence)
        if not kind:
            kept.append(sentence)
        elif kind not in told:
            told.add(kind)
            kept.append(LINES[kind])
    return " ".join(kept)


def asks_write(words: str) -> bool:
    """True when what you said asks for something to be saved, removed or sent: his answer is then checked whole."""
    return bool(_ASKS_WRITE.search(words or ""))
