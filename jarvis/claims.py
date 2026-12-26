"""He may only say "saved", "noted", "updated", "removed" or "sent" when a tool that does that ran and worked.
The model's words are checked here against the tool record, never against what it says it did."""
import re

from . import config

_KINDS = {"save": r"saved|noted|stored|recorded|remembered|added|updated", "remove": r"removed|deleted|erased|forgot(?:ten)?", "send": r"sent|emailed|messaged"}
# tools that can really do it; keyboard and mouse tools count because "save the file" is done with them
_PC = {"pc_click", "pc_press", "pc_type", "pc_type_window", "pc_use", "pc_tabs"}
_DOERS = {"save": _PC | {"remember_fact", "add_note", "learn_correction"}, "remove": _PC | {"forget_fact", "delete_note", "clear_chat_history"}, "send": _PC}
_ALL = "|".join(_KINDS.values())
_WHO = re.escape(config.USER_NAME) + "|" if config.USER_NAME else ""  # "Noted Sam"
_CLAIM = re.compile(
    rf"\bI(?:'ve|'m| have| am)?(?:\s+(?!you\b)[\w,]+){{0,4}}?\s+(?P<a>{_ALL})\b"                      # I have securely saved
    rf"|(?:\byour\b[^.!?]{{0,40}}?|\b(?:it|that)\b)(?:'s| is| has been| have been)(?:\s+\w+){{0,2}}?\s+(?P<b>{_ALL})\b"  # your number is now updated
    rf"|^\W*(?:(?:ok|okay|done|sure|alright|got it)\W+)*(?P<c>saved|noted|updated|removed|deleted|sent)\b(?=\W*(?:$|,|{_WHO}that|it\b))",  # "Noted."
    re.I)
_NOT = re.compile(r"\b(?:not|never|nothing|no)\b|n't\b|\b(?:should|shall|would|will|can|could|may) I\b|\bif\b", re.I)
_ASKS_WRITE = re.compile(r"\b(save|note|remember|update|remove|delete|forget|erase|send)\b", re.I)
_SENTENCES = re.compile(r"(?<=[.!?])\s+")
# "I have initiated the close sequence again": something done on the PC, said with no tool behind it
_DID = re.compile(r"\bI(?:'ve| have)?(?:\s+(?:just|already|now|also|successfully|gone ahead and))*\s+(?:opened|closed|clicked|pressed|typed|"
                  r"started|launched|switched|minimi[sz]ed|maximi[sz]ed|initiated|created|scrolled|restarted|paused|played|turned|set)\b|^\W*(?:all )?done\b(?=\W*$)", re.I)
_LOOKING = {"get_time", "web_search", "recall_facts", "list_notes", "search_notes", "search_studystash", "system_check", "system_details",
            "list_timers", "offline_help", "pc_look", "pc_read_screen", "pc_wait", "pc_wait_for", "find_file", "list_jobs", "research_report", "learn_correction"}  # request.LOOKS (which imports this)
_ASKS_PAST = re.compile(r"^\W*(?:(?:hey )?jarvis\W+)?(?:did|have|what did|when did) (?:you|we)\b", re.I)
UNSURE = "I tried, but I can't confirm it worked."
LINES = {"act": UNSURE, "save": UNSURE, "remove": UNSURE, "send": UNSURE,
         "later": "I can't watch for that yet, so nothing is waiting. Tell me once you see it, and I'll do it then."}


# "I'll keep an eye out and close it once it launches": a promise to act later. Only a timer or a window watch can back it.
_ILL = r"\bI(?:'ll| will| shall|'m going to| am going to|'m gonna)\b"
_WHEN = r"\b(?:when|once|whenever|as soon as|the moment)\s+(?!you\b|your\b|you're\b|I\b|I'm\b|I've\b)"
_LATER = re.compile(
    rf"{_ILL}(?:\s+\w+){{0,4}}?\s+(?:keep(?:ing)?\s+(?:\w+\s+){{0,2}}?(?:eye|watch|tabs|checking|monitoring)(?!\s+on the board)|watch for|monitor|look out|"
    rf"wait (?:for(?!\s+(?:you|your)\b)|until(?!\s+you)|till(?!\s+you))|remind you|notify|alert you)"
    rf"|\bI(?:'m| am)\s+(?:now\s+)?(?:keeping an eye|watching for|waiting for(?!\s+(?:you|your)\b)|monitoring)\b"
    rf"|{_ILL}[^.!?]{{0,80}}?{_WHEN}"  # I'll close it once it launches
    rf"|{_WHEN}[^.!?,]{{0,60}},?\s*{_ILL}",  # once it launches, I'll close it
    re.I)
_LATER_NOT = re.compile(r"\b(?:not|never|nothing|no)\b|n't\b|\b(?:should|shall|would|can|could|may) I\b", re.I)
_HANDS = re.compile(r"\b(?:close|click|press|type|send|launch|start|play|pause|mute|quit|shut|switch|minimi[sz]e)\b", re.I)  # a timer cannot
_ASKS_LATER = re.compile(r"\b(?:when|once|as soon as|whenever|after)\b.{3,}|\b(?:remind me|keep an eye|watch (?:for|out|the)|wait (?:for|until|till))\b", re.I)


def _later(sentence: str, ran: set) -> bool:
    """True when `sentence` promises something for later that nothing was started to do."""
    found = _LATER.search(sentence)
    if not found or sentence.rstrip().endswith("?") or _LATER_NOT.search(sentence[:found.end()]):
        return False
    verbs = {v.lower() for v in _HANDS.findall(sentence)}
    if "close_when_appears" in ran and verbs <= {"close"}:
        return False
    return not ran & {"set_timer", "tell_when_appears", "start_research", "start_background_job", "create_routine"} or bool(verbs)


done = set()  # tools that have worked in this conversation (cleared when a new one starts)
# what each thing he says he did can have been done with
_HOW = {"clos": {"pc_close_tab", "pc_tabs", "pc_press", "pc_click", "pc_steps", "system_action"},
        "open": {"open_app", "open_file", "open_website", "windows_search", "pc_tabs", "pc_press", "pc_steps", "pc_click"},
        "typ": {"pc_type", "pc_type_window", "pc_use", "pc_steps"}, "click": {"pc_click", "pc_use", "pc_steps"},
        "press": {"pc_press", "pc_click", "pc_steps"}}


def _backed(said: str, acts: list, ran: set) -> bool:
    """The record shows that what he says he did was done: now, or earlier in this conversation."""
    said = said.lower()
    if said.strip(" .!").endswith("done"):  # "Done." is about the job in hand: its newest action must have worked
        return acts[-1] == "ok" if acts else bool(ran - _LOOKING)
    how = next((tools for verb, tools in _HOW.items() if verb in said), None)
    return bool(ran & how if how else ran - _LOOKING)


def _kind(verb):
    return next(k for k, v in _KINDS.items() if re.fullmatch(v, verb, re.I))


def unproven(req, text: str, words: str = "") -> str:
    """"" when the record backs every claim in `text`, else the kind of the first one it does not back.
    `words`: what you said, when there is no request to take it from."""
    here = {name for name, r in (req.results if req is not None else ()) if r.status == "ok"}
    done.update(here - _LOOKING)
    acts = [r.status for n, r in (req.results if req is not None else ()) if n not in _LOOKING]
    # WHY: "I removed the duplicate tab", said a turn later, is true and must not be answered with "nothing was run". But when this
    # job was tried, only its own record counts: a click that worked earlier does not make this one done
    ran = here if acts else here | done
    asked_past = bool(_ASKS_PAST.search(words or (req.words if req is not None else "")))
    for sentence in _SENTENCES.split((text or "").strip()):
        if _later(sentence, here):
            return "later"
        match = _CLAIM.search(sentence)
        kind = _kind(match["a"] or match["b"] or match["c"]) if match else ""
        if not match:
            match = _DID.search(sentence)
            kind = "act" if match and not asked_past and not re.search(r"\b(?:earlier|before)\b", sentence, re.I) else ""
        if not kind or sentence.rstrip().endswith("?") or _NOT.search(sentence[:match.end()]):
            continue
        if not (_backed(match[0], acts, ran) if kind == "act" else ran & _DOERS[kind]):
            return kind
    return ""


def honest(req, text: str, words: str = "") -> str:
    """`text` with each unproven claim sentence swapped for the truth (said once)."""
    if not unproven(req, text, words):
        return text
    kept, told = [], set()
    for sentence in _SENTENCES.split(text.strip()):
        kind = unproven(req, sentence, words)
        if not kind:
            kept.append(sentence)
        elif kind not in told:
            told.add(kind)
            kept.append(LINES[kind])
    return " ".join(kept)


def asks_write(words: str) -> bool:
    """True when what you said asks for something to be saved, removed, sent or done later: his answer is then checked whole."""
    return bool(_ASKS_WRITE.search(words or "") or _ASKS_LATER.search(words or ""))
