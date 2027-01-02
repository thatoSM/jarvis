"""The ONE checkpoint before anything is said, for Live, typed text, the offline model and the local voice.

What may be said must match how the tools went (their status, never their wording), carry the same numbers and clock time,
hold no screen positions, tool names or plans, and say nothing twice."""
import re

from . import chesspage, chesstalk, claims, figures, request, result as res, sight
from .clocktime import exact, times_said

_TOOL_NAMES = re.compile(r"\b(pc_\w+|open_app|open_website|windows_search)\b|\b(window|typing|type|click|press|screen) tool\b|"
                         r"\b(i'?ll|i will|i'?m going to|i am going to|let me)\s+(use|call)\b[^.!?]*(?<!snipping )\b(tool|function)\b", re.I)
# once a tool has been used, any "I'll try / let me click" is a plan: only the result is for your ears
_PLAN = re.compile(_TOOL_NAMES.pattern + r"|\b(i'?ll|i will|i'?m going to|i am going to|i need to|let me)\s+(now\s+|first\s+|then\s+|just\s+)?"
                   r"(try|use|call|check|look|click|type|take|press|switch|open|search|find|scroll|move|attempt)\b|"
                   r"\b(different|another) (route|approach|method)\b|\bcoordinates?\b", re.I)
# "at coordinates 106, 254": screen positions are never said
_COORDS = re.compile(r"\s*(\b(at|on)\s+)?(\bthe\s+)?(\bscreen\s+)?\b(coordinates?|position)\s*:?\s*\(?\s*\d{1,4}\s*(,|and|by|x)\s*\d{1,4}\s*\)?|"
                     r"\s*\bat\s+\(?\d{2,4},\s+\d{2,4}\b\)?|"
                     r"\s*(\bat\s+)?\(?\bx\s*[=:]?\s*\d{1,4}\s*(,|and)?\s*y\s*[=:]?\s*\d{1,4}\b\)?", re.I)
# words that only say work is starting: not yet the answer
_PREAMBLE = re.compile(r"^\W*(?:(?:on it|on|it|okay|ok|sure|one moment|just a (?:moment|second|sec)|let me[^.!?]*|i'll[^.!?]*|i will[^.!?]*)\W*)*$", re.I)
_VAGUE = re.compile(r"\b(just gone|just after|just before|about|around|almost|nearly|roughly)\b", re.I)
_SENTENCES = re.compile(r"(?<=[.!?])\s+")
# the model asking YOU for permission in words: the tool asks the real yes/no, so this is never enough
_PERMISSION = re.compile(
    r"\b(please )?confirm\b[^.!?]*\b(if|that|whether|you|before)\b|\bconfirm (this|the) (action|click)\b|"
    r"\b(would you like|do you want|you want|want) me to\b|\b(should|shall) i\b|"
    r"\b(may|can|could) i (go ahead|proceed|click|press|send|submit|close|open|type|delete)\b|"
    r"\b(is it|would it be) (ok|okay|alright|all right|fine) (if|for me to)\b|\bare you sure\b|"
    r"\b(i need|i'll need|i will need|waiting for) your (permission|confirmation|approval)\b|\bsay yes\b", re.I)
_ASKS_WHAT = re.compile(r"\b(which|what|where|who|whom|when|how)\b", re.I)
_ACTION_WORDS = re.compile(r"\b(click|press|tap|hit|send|submit|post|delete|remove|close|open|type|write|enter|buy|pay|order|install|"
                           r"start|run|launch|switch|shut)\b", re.I)
_CLAIMS = re.compile(r"\b(clicked|pressed|sent|submitted|posted|deleted|removed|closed|opened|typed|written|wrote|bought|paid|"
                     r"installed|started|launched|switched|done)\b", re.I)
_BESIDE = re.compile(r"\b(alongside|side[- ]by[- ]side|next to|beside|same window)\b", re.I)
_NEGATED = re.compile(r"\b(not|cannot|unable)\b|n't\b", re.I)
APART = "I opened it in your normal browser, not in the window with that page."
NO_CHESS = "I don't help with a game against a real person."
NO_ANSWER = "Sorry, I did not get an answer to that. Please ask me again."
ANSWERED, DONE, FAILED, ASKED = "answered", "done", "failed", "asked"


_ADDRESS = re.compile(r"\b(?:https?://(?:www\.)?|www\.)([\w-]+)(?:\.[\w-]+)*(?:[/?#][^\s]*[^\s.,!?)])?/?")


def clean(req, text: str, whole: bool = True) -> str:
    """`text` without positions, tool names or plans, and with the time and figures exactly as the PC gave them.
    `whole` is False for one sentence of a longer answer: then only a WRONG time or number is replaced."""
    out = _ADDRESS.sub(r"\1", _COORDS.sub("", text or ""))  # a web address is never said or captioned: only the site's name
    pattern = _PLAN if req is not None and (req.strict or req.calls) else _TOOL_NAMES
    if pattern.search(out):
        out = " ".join(s for s in _SENTENCES.split(out.strip()) if not pattern.search(s))
        out = "" if _PREAMBLE.match(out) else out
    if req is None or not out or _PREAMBLE.match(out):
        return out
    if req.apart:
        parts = _SENTENCES.split(out.strip())
        claimed = [s for s in parts if _BESIDE.search(s) and not _NEGATED.search(s)]
        if claimed:  # WHY: "alongside your search" was said of a tab in another window
            out = " ".join(dict.fromkeys(APART if s in claimed else s for s in parts))
    clock = req.clock()
    if clock:
        hour, minute = clock
        said = times_said(out)
        wrong = not all(exact(t, hour, minute) for t in said) or bool(said and _VAGUE.search(out))
        if wrong or (whole and not said and re.search(r"\btime\b", req.words, re.I)):
            return f"The time is {hour:02d}:{minute:02d}."
    if req.figures:
        need, known, line = req.figures
        if whole and not figures.same_numbers(out, need, known):
            return line  # a number was changed on the way: the tool's own answer is said instead
        if not whole and not figures.same_numbers(out, [], known):
            return line
    return out


def asks_permission(text: str) -> bool:
    """True when the answer asks you to allow something, and does not also claim that something was done."""
    text = text or ""
    # WHY: "Which app would you like me to open?" asks what you want, not to be allowed: prompting him then ran an old request
    asked = any(not _ASKS_WHAT.search(text[max(text.rfind(mark, 0, m.start()) for mark in ".!?") + 1:m.start()])
                for m in _PERMISSION.finditer(text))
    return asked and not _CLAIMS.search(text)


_ASKS_DO = re.compile(
    r"^\W*(?:(?:hey|ok|okay|please|now|jarvis|so|and|no|can you|could you|would you|will you|go ahead and|i want you to|i need you to|i wanted you to)\W+)*"
    r"(?:click|tap|press|open|close|type|put on|play|launch|start|switch to|go to|take me to|"
    r"(?:find|show) me (?:the|a|an)\b[^.?!]*\b(?:page|website|site|video|channel)\b)\b"
    r"|\bclick (?:on|the) ", re.I)


def asks_to_do(words: str) -> bool:
    """You asked for something to be done on the PC (opened, clicked, played, a page shown), not asked about it."""
    return bool(_ASKS_DO.search(words or "")) and not re.search(r"\bhow\b|\bteach\b", words or "", re.I)


_QUESTION = re.compile(r"^\W*(?:(?:hey|ok|okay|so|and|now|jarvis|please|but|well|bro)\W+)*(?:what|who|whose|which|why|when|where|how|is|are|am|was|"
                       r"were|does|did|do|will|would|should|could|can|tell me|any idea)\b", re.I)
_DOING = r"(?:open|close|click|press|play|type|write|save|launch|start|switch|put|set|turn|make|go|search|delete|remove|send|fix|show me the page)"
# a request worded as a question ("can you open it?"), or a job after the question ("..., then close it")
_ASKED_TO = re.compile(rf"\b(?:can|could|would|will) you\b[^.?!]*\b{_DOING}\b|\b(?:then|and) {_DOING}\b|\bi (?:want|need|wanted) you to\b", re.I)


def is_question(words: str) -> bool:
    """You asked to be told something, not to have something done (29 December: a question sent him clicking over a game)."""
    words = (words or "").strip()
    # "I want to play d4, is that good?": the last clause asks, whatever came before it
    asks = _QUESTION.search(words) or (words.endswith("?") and _QUESTION.search(re.split(r"[,.;!]\s*", words)[-1]))
    return bool(asks) and not asks_to_end(words) and not _ASKED_TO.search(words) and not any(asks_to_do(s) for s in re.split(r"[.?!]+", words))


_ASKS_TO_END = re.compile(r"\b(?:can|could|shall) we (?:please )?(?:stop|end|finish|leave it|call it a (?:day|night)|wrap (?:this |it )?up)\b", re.I)


def asks_to_end(words: str) -> bool:
    """"Can we stop here?" is a goodbye put as a question."""
    return bool(_ASKS_TO_END.search(words or ""))


def last_sentence(words: str) -> str:
    """Your newest sentence. A short one ("Thank you.") takes the one before it along."""
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s*", words or "") if p.strip()]
    if len(parts) > 1 and len(parts[-1].split()) < 3:
        return " ".join(parts[-2:])
    return parts[-1] if parts else ""


_ASKS_MOVE = re.compile(r"\b(?:best|good|my|a|next) move\b|\bwhat (?:do|can|should) i play\b|\bshould i play\b", re.I)
NOT_CHECKED = "I could not check that move, so I give no verdict on it."


def asks_move(words: str) -> bool:
    return bool(_ASKS_MOVE.search(words or "")) or chesstalk.names_a_move(words or "")


def unproven_verdict(req, words: str, text: str) -> bool:
    """A verdict on a move with no successful Stockfish result for that move in this request."""
    if not chesstalk.model_claims(text):
        return False
    calls = [(args, res.of(result)) for (name, args, *_), (_n, result) in zip(req.calls, req.results) if name == "stockfish"] if req else []
    named = re.findall(r"[a-h][1-8]", (words or "").lower())
    for args, result in calls:
        move = str((args or {}).get("move") or "").lower()
        if getattr(result, "page", None) not in (None, "", sight.foreground_title()):
            continue  # read from another page
        if result.status == res.OK and (not named or not move or named[-1] in move):
            return False
    return bool(calls or _ASKS_MOVE.search(words or "") or chesstalk.names_a_move(words or ""))


def wants_action(words: str) -> bool:
    """True when what you said asks for something to be done, not just looked at or answered."""
    return bool(_ACTION_WORDS.search(words or ""))


def unrepeated(text: str) -> str:
    """The same sentence is never said twice in one answer."""
    kept, seen = [], set()
    for sentence in _SENTENCES.split((text or "").strip()):
        key = " ".join(re.findall(r"[a-z0-9]+", sentence.lower()))
        if not key or len(key) < 12 or key not in seen:  # "No. No." is speech; a whole sentence twice is a fault
            kept.append(sentence)
        seen.add(key)
    return " ".join(kept)


def person_help(text: str) -> bool:
    """True when `text` praises or suggests a move while the game in front may be against a real person."""
    if not chesstalk.model_claims(text):
        return False
    title = sight.foreground_title()
    url = chesspage.front_address() if "chess.com" in title.lower() else ""
    refused = bool(chesspage.engine_refusal(title, url=url))
    print(f"[chess] a move was talked about over {chesspage.safe_seen(title, url)}{': against a person' if refused else ''}")
    return refused


def no_chess(req, text: str) -> str:
    """Never chess help in a game against a person: those sentences are swapped for the plain refusal."""
    if not person_help(text):
        return text
    kept = [s for s in _SENTENCES.split(text.strip()) if not chesstalk.model_claims(s)]
    return " ".join([*kept, NO_CHESS])


_DENIES = re.compile(r"(?:\b(?:not|never|unable to|failed to)\b|n't\b)[^.!?]{0,30}\b(?:click|press|select|happen|work|chang)\w*|"
                     r"\bnothing (?:happened|changed|was (?:clicked|pressed))\b|\bclick\w*\b[^.!?]{0,20}(?:\bfailed\b|\bnot\b|n't\b)", re.I)
CLICKED = "I did that, and the screen changed."


def no_denial(req, text: str) -> str:
    """After a click that changed the screen, no sentence may say it did not happen."""
    if req is None or not req.clicked or set(req.problems) - {"input"} or not _DENIES.search(text or ""):
        return text  # (something other than a click failed too: that sentence may well be about it)
    kept = [s for s in _SENTENCES.split(text.strip()) if not _DENIES.search(s)]
    return " ".join([req.problem() or CLICKED, *kept])


def _checked(req, text: str, whole: bool) -> str:
    text = no_chess(req, text) if text else text
    out = clean(req, text, whole)
    if not out:
        return ""
    if req is not None and req.false_claim(out):
        out = req.problem()  # it sounded like it worked and the tool says otherwise
    out = claims.honest(req, no_denial(req, out))
    if claims.unlooked(req, out):
        out = "I did not get a look at your screen. Please ask me again."
    if req is not None and req.admits(out):
        req.admitted = True
    return unrepeated(out)


def sentence(req, text: str) -> str:
    """One sentence of a streamed answer, on its way to the voice. "" = say nothing."""
    out = _checked(req, text, whole=False)
    if req is None or not out:
        return out
    if len(out) >= 12 and req.already_said(out):
        return ""
    req.spoken.append(out)
    return out


def answer(req, text: str) -> str:
    """A whole answer. It is never empty: when there is nothing to say, what happened is said instead."""
    text = "" if (text or "").strip() == "(no reply)" else (text or "")
    out = _checked(req, text, whole=True)
    if req is not None and req.problem() and not req.admitted:
        out = req.problem() if not out else out
    return out or (req.outcome() if req is not None else "") or NO_ANSWER


def local(reply) -> str:
    """What a command done on this PC may say: a failure in its plain sentence, never words meant for the model."""
    # WHY: a tool's own sentence for you wins; the rest of its text is notes for the model and is never said
    if isinstance(reply, res.Result) and (reply._say or reply.status not in (res.OK, res.PARTIAL) or re.search(r"pc_|tell the user", reply, re.I)):
        text = reply.say
    else:
        text = str(reply or "")
    return clean(None, text) or NO_ANSWER


def ending(req, said: str) -> str:
    """How this request ended: answered, done, failed or asked. Decided from the tools' statuses."""
    results = req.results if req is not None else []
    if results and results[-1][1].status == res.ASKED:
        return ASKED
    if (req is not None and req.problem()) or not (said or "").strip() or said == NO_ANSWER:
        return FAILED
    if said.rstrip().endswith("?"):
        return ASKED
    if any(name not in request.READS and r.status == res.OK for name, r in results):
        return DONE
    return ANSWERED
