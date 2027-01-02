"""He may only say done, typed, saved, opened, closed (and the like) when the tool for that exact action worked THIS turn.
The model's words are checked here against the tool record, never against what it says it did."""
import re

from . import config, winapi, winfocus

_KINDS = {"save": r"saved", "note": r"noted|stored|recorded|remembered|added|updated", "remove": r"removed|deleted|erased|forgot(?:ten)?", "send": r"sent|emailed|messaged"}
# tools that can really do it; keyboard and mouse tools count because "save the file" is done with them
_PC = {"pc_click", "pc_press", "pc_type", "pc_type_window", "pc_use", "pc_tabs"}
_MEMORY = {"remember_fact", "add_note", "learn_correction"}
# "saved" needs a real save: a memory or note tool, or a step that saved (a click that only closed a window is not one)
_DOERS = {"save": _MEMORY | {"save_step"}, "note": _PC | _MEMORY, "remove": _PC | {"forget_fact", "delete_note", "clear_chat_history"}, "send": _PC}
_ALL = "|".join(_KINDS.values())
_WHO = re.escape(config.USER_NAME) + "|" if config.USER_NAME else ""  # "Noted Sam"
_CLAIM = re.compile(
    rf"\bI(?:'ve|'m| have| am)?(?:\s+(?!you\b)[\w,]+){{0,4}}?\s+(?P<a>{_ALL})\b"                      # I have securely saved
    rf"|(?:\byour\b[^.!?]{{0,40}}?|\b(?:it|that)\b)(?:'s| is| has been| have been)(?:\s+\w+){{0,2}}?\s+(?P<b>{_ALL})\b"  # your number is now updated
    rf"|^\W*(?:(?:ok|okay|done|sure|alright|got it)\W+)*(?P<c>saved|noted|updated|removed|deleted|sent)\b(?=\W*(?:$|,|{_WHO}that|it\b))",  # "Noted."
    re.I)
_NOT = re.compile(r"\b(?:not|never|nothing|no)\b|n't\b|\b(?:should|shall|would|will|can|could|may) I\b|\bif\b", re.I)
_ASKS_WRITE = re.compile(r"\b(save|note|remember|update|remove|delete|forget|erase|send|type|write|open|close)\b", re.I)
_SENTENCES = re.compile(r"(?<=[.!?])\s+")
# "Notepad is closed", "both windows have been closed": no "I" in them, and still a claim about the job
_SHUT = re.compile(r"\b(?:tabs?|windows?|notepads?|browser|app|it|that|chrome|edge|brave|youtube|calculator|file)\b[^.!?]{0,30}?"
                   r"(?:\b(?:is|are)(?: now| both)? closed\b(?! (?:on|for)\b)|\b(?:has|have) been closed\b)|^\W*closed\b(?=\W*(?:$|the\b|both\b|all\b|it\b))", re.I)
# "is now playing", "I've selected their most recent video": only sound coming out of the PC backs these
_PLAYING = re.compile(r"\bnow playing\b|\b(?:video|song|music|track|episode|it|that)(?:'s| is)(?: now)? playing\b|^\W*playing\b(?! (?:chess|a game|games)\b| (?:[KQRBN]?[a-h1-8]?x?[a-h][1-8]|O-O|(?:the|your) (?:pawn|knight|bishop|rook|queen|king))\b[^.!?]{0,40}\b(?:is|would|will|looks?|gives?|loses?|keeps?)\b)"
                      r"|\bI(?:'m| am|'ve| have)?(?: now| just| successfully)? (?:played|playing|started playing)\b"
                      r"|\bI(?:'ve| have)? [^.!?]{0,60}\b(?:started|put on)\b[^.!?]{0,40}\b(?:video|song|track|episode|upload|clip)\b", re.I)
# "I've selected their newest video": that it was opened, which only an address-checked open backs. That it plays is _PLAYING's.
_PICKED = re.compile(r"\bI(?:'ve| have)? [^.!?]{0,60}\b(?:selected|clicked)\b[^.!?]{0,40}\b(?:video|song|track|episode|upload|clip)\b", re.I)
# "I have initiated the close sequence again": something done on the PC, said with no tool behind it
# "I've got the channel open" while a page of search results is in front: the address says it is not
_CHANNEL_OPEN = re.compile(r"\b(?:got|opened|gone to|navigated to)\b[^.!?]{0,60}\b(?:channel|profile)\b(?![^.!?]{0,10}\bsearch)"
                           r"|\b(?:channel|profile) is (?:now )?open\b", re.I)


def _search_page_in_front() -> bool:
    from . import sight, uia, winfocus  # here: they are heavy, and only this one sentence needs them
    if not winfocus.is_browser(sight.foreground_title() or ""):
        return False
    address = str((uia.links(winfocus.front()) or {}).get("url") or "")
    return bool(re.search(r"/results\?|/search\b|[?&](?:q|search_query)=", address))


_DID = re.compile(r"\bI(?:'ve| have)?(?:\s+(?:just|already|now|also|successfully|gone ahead and))*\s+(?:opened|closed|clicked|pressed|typed|"
                  r"started|launched|switched|minimi[sz]ed|maximi[sz]ed|initiated|created|scrolled|restarted|paused|played|turned|set)\b|\bI did(?:\s+(?:just|already|actually|indeed))*\s+(?:open|close|click|press|type|start|launch)\b|^\W*(?:all )?done\b(?=\W*$)", re.I)
_LOOKING = {"get_time", "web_search", "recall_facts", "list_notes", "search_notes", "search_studystash", "system_check", "system_details",
            "list_timers", "offline_help", "pc_look", "pc_read_screen", "pc_wait", "pc_wait_for", "find_file", "list_jobs", "research_report", "learn_correction"}  # request.LOOKS (which imports this)
_BUT_FAILED = re.compile(r"\bbut\b.*(?:\bcould not\b|\bcouldn't\b|\bdid not\b|\bdidn't\b|\bfailed\b)", re.I)
_ASKS_PAST = re.compile(r"^\W*(?:(?:hey )?jarvis\W+)?(?:did|have|what did|when did|why did) (?:you|we)\b", re.I)
_PAST = re.compile(r"\b(?:earlier|before|already)\b", re.I)
_SAVE_BUTTON = re.compile(r"^\W*(?:(?:double|right)?click )?&?save(?: (?:changes|file|settings|now|all))?(?:\s*\(.*\))?\W*$", re.I)
UNSURE = "I tried, but I can't confirm it worked."
NOT_DONE = "I did not do that."
LINES = {"play": "I can't hear anything playing, so I can't say it started.", "shut": UNSURE, "act": UNSURE, "save": UNSURE, "note": UNSURE, "remove": UNSURE, "send": UNSURE,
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
last_close = None  # (status, target) of the newest try to close anything in this conversation, whatever request it was in


def note_close(status: str, target: str) -> None:
    global last_close
    last_close = (status, re.sub(r"(?i)\.exe$", "", str(target or "").strip()))


def forget() -> None:
    """A new conversation: nothing done in an earlier one backs what he says in it."""
    global last_close
    done.clear()
    last_close = None


def _open_window(name: str) -> bool:
    return len(name) > 2 and any(name.lower() in title.replace("\u200b", "").lower() for _handle, title in winfocus.windows())
# what each thing he says he did can have been done with
_HOW = {"clos": {"pc_close_tab", "pc_tabs", "pc_press", "pc_click", "pc_use", "close_step", "system_action"},
        "open": {"open_app", "open_file", "open_website", "windows_search", "web_open", "pc_open_link", "pc_tabs", "pc_press", "pc_steps", "pc_click", "pc_use"},
        "typ": {"pc_type", "pc_type_window", "pc_use", "pc_steps", "web_type"}, "click": {"pc_click", "pc_use", "pc_steps", "web_click"},
        "press": {"pc_press", "pc_click", "pc_steps", "web_press"}}


def is_save(name: str, args: dict, result) -> bool:
    """True when this working tool call really saved something: the unsaved mark went, or a Save button was clicked."""
    if getattr(result, "status", "") != "ok":
        return False
    if result.checked in ("the unsaved mark is gone", "the file on disk holds the text", "the file is on the disk"):
        return True
    args = args or {}
    if name == "pc_use":
        return not args.get("text") and bool(_SAVE_BUTTON.match(str(args.get("control", ""))))
    if name == "pc_steps":  # a ctrl+s step is marked by pc_steps itself, only when it was proved
        return any("click" in s.lower() and _SAVE_BUTTON.match(s) for s in map(str, args.get("steps") or ()))
    return False


def is_save_button(label: str) -> bool:
    return bool(_SAVE_BUTTON.match(label or ""))


def clicked_save(result, label: str):
    """Mark a click that worked on a button called Save."""
    if _SAVE_BUTTON.match(label or "") and getattr(result, "status", "") == "ok":
        result.save_step = True
    return result


def _acts(req) -> list:
    """(tool, status) of everything that was tried this turn, a save step also under its own name."""
    out = []
    for name, r in (req.results if req is not None else ()):
        if name == "pc_open_link" and getattr(r, "checked", "") == "read the links":
            continue  # only read the list
        if name in _LOOKING - _MEMORY:  # a memory tool looks like a read to the rest, but it does save a note
            continue
        out.append((name, r.status))
        if getattr(r, "close_step", False):
            out.append(("close_step", r.status))
        if getattr(r, "save_step", False) or getattr(r, "checked", "") == "the unsaved mark is gone":
            out.append(("save_step", "ok"))
    return out


def _backed(tools, acts: list, past: bool, asked: bool = False, partly: bool = False) -> bool:
    """The newest try with one of `tools` this turn worked. With no try this turn, only talk about the past may rest on
    what worked earlier in this conversation. `asked`: you asked what he did (it may be from an earlier conversation)."""
    tried = [status for name, status in acts if tools is None or name in tools]
    if tried:
        return "ok" in tried if partly else tried[-1] == "ok"  # "I clicked, but the next step failed"
    return past and (asked or bool(done & tools if tools is not None else done))


def _kind(verb):
    return next(k for k, v in _KINDS.items() if re.fullmatch(v, verb, re.I))


# what he says he clicked: the words after the verb, up to where the sentence turns to something else
_WHAT = re.compile(r"\b(?:[Cc]licked|[Pp]ressed|[Tt]apped|[Ss]elected|[Cc]hosen|[Pp]icked)(?:\s+on)?\s+(?P<what>[^.!?,;]*?)(?=\s+(?:on|in|at|for|to|and|so|with|from|of)\b|[.!?,;]|$)")


def _misnamed(req, sentence: str) -> bool:
    """He names (with a capital) a thing as clicked, and the only clicks that worked were by numbers on a differently named spot."""
    worked = [(name, r) for name, r in (req.results if req is not None else ()) if name in _HOW["click"] and r.status in ("ok", "unconfirmed")]
    if not worked or any(name != "pc_click" or getattr(r, "named", None) is None for name, r in worked):
        return False
    found = _WHAT.search(sentence)
    named = [w.lower() for w in re.findall(r"\b[A-Z][\w+#-]*", found["what"]) if w not in ("I", "The", "A", "An")] if found else []
    seen = " ".join(r.named for _name, r in worked).lower()
    return any(not re.search(rf"(?<!\w){re.escape(w)}(?!\w)", seen) for w in named)


# "I don't see a chessboard on your screen": a claim about the screen like any other
_UNSEEN = re.compile(r"(?:\bI(?:'m| am)?(?:\s+\w+){0,2}?\s+(?:(?:do|can|could|did)(?:\s*not|n't)|can't|not)(?:\s+\w+){0,2}?\s+(?:see|seeing|find)\b"
                     r"|\bthere(?:'s| is| are|'re)?\s+(?:no|nothing|not (?:a|an|any))\b)[^.!?]{0,60}\bon (?:your|the|this) (?:screen|page|window|monitor)\b"
                     r"|\b(?:that|the|this) (?:image|picture|screenshot|screen|page|window) (?:does(?: not|n't) (?:show|have|contain)|shows no|has no)\b", re.I)
_EYES = {"pc_look", "pc_read_screen", "pc_use", "pc_open_link", "pc_wait_for", "pc_click", "stockfish", "camera_look"}


def unlooked(req, text: str) -> bool:
    """True when he says something is not on the screen and nothing has looked at it for these words."""
    results = req.results[getattr(req, "heard_from", 0):] if req is not None else ()
    return bool(_UNSEEN.search(text or "")) and not any(name in _EYES for name, _result in results)


_CLOSED = re.compile(r"\bclosed\b(?! (?:on|for)\b)", re.I)


def _still_there(sentence: str) -> str:
    """The app he says is closed while its window can be seen right now, else "". WHY: a close made before the typing, then a new
    window, was reported as "typed in, and then closed"."""
    found = _CLOSED.search(sentence)
    if not found or sentence.rstrip().endswith("?") or _NOT.search(sentence[:found.end()]):
        return ""
    apps = {re.split(r"\s+[-\u2013\u2014]\s+", title.replace("\u200b", "").strip())[-1].strip("* ")  # "x - Notepad" -> "Notepad"
            for _handle, title in winfocus.windows()}
    apps = {a for a in apps if len(a) > 2}
    named = lambda text: [(m.start(), a) for a in apps for m in re.finditer(rf"(?<!\w){re.escape(a)}(?!\w)", text, re.I)]
    after = sentence[found.end():]
    if direct := [a for at, a in named(after) if at <= 8]:  # "closed Notepad", "closed the Calculator"
        return direct[0]
    if re.match(r"\W*(?:$|it\b|again\b|now\b|too\b|as well\b)", after):  # "... and then closed": the thing named before it
        return max(named(sentence[:found.start()]), default=(0, ""))[1]
    return ""


_IS_OPEN = re.compile(r"\b(?:is|are)\s+(?:now\s+)?(?:open|running|up)\b|\bopened\b", re.I)


def _not_installed(req) -> set:
    """The apps this request tried to open and could not, with no later try that did."""
    missing = set()
    calls, results = getattr(req, "calls", None), getattr(req, "results", None)
    if not isinstance(calls, list) or not isinstance(results, list):
        return missing
    for call, (_n, result) in zip(calls, results):
        if call[0] == "open_app":
            app = str((call[1] or {}).get("app_name") or (call[1] or {}).get("name") or "").strip().lower()
            if app:
                missing.add(app) if result.status == "failed" else missing.discard(app)
    return missing


def unproven(req, text: str, words: str = "") -> str:
    """"" when the record backs every claim in `text`, else the kind of the first one it does not back.
    `words`: what you said, when there is no request to take it from."""
    acts = _acts(req)
    for name, status in acts:
        done.add(name) if status == "ok" else done.discard(name)
    here = {name for name, status in acts if status == "ok"}
    asked_past = bool(_ASKS_PAST.search(words or (req.words if req is not None else "")))
    missing = _not_installed(req)
    for sentence in _SENTENCES.split((text or "").strip()):
        if (any(app in sentence.lower() for app in missing) and _IS_OPEN.search(sentence) and not _NOT.search(sentence)
                and not re.search(r"\b(web ?site|site|page|browser)\b", sentence, re.I)):
            return "act"  # 2 January: the app was not there, its website was opened, and he said the app was open
        if _later(sentence, here):
            return "later"
        if not config.SOLVER and (app := _still_there(sentence)):  # solver on: its fresh look judges "closed"
            if req is not None:
                req.still_open = app
            return "there"
        playing = _PLAYING.search(sentence)
        if playing and not (sentence.rstrip().endswith("?") or _NOT.search(sentence[:playing.end()])):
            if not winapi.sound_playing():
                return "play"
            continue
        if (picked := _PICKED.search(sentence)) and not (sentence.rstrip().endswith("?") or _NOT.search(sentence[:picked.end()])):
            if not _backed({"pc_open_link", "web_click", "web_play"}, acts, False):
                return "act"
            continue
        if _CHANNEL_OPEN.search(sentence) and not _NOT.search(sentence) and _search_page_in_front():
            return "act"
        match = _CLAIM.search(sentence)
        kind = _kind(match["a"] or match["b"] or match["c"]) if match else ""
        if not match:
            match = _DID.search(sentence)
            kind = "act" if match else ""
        if not match:
            match = _SHUT.search(sentence)
            kind = "shut" if match else ""
        if not kind or sentence.rstrip().endswith("?") or _NOT.search(sentence[:match.end()]):
            continue
        past = (asked_past or bool(_PAST.search(sentence))) and not re.search(r"\bagain\b|\bjust now\b", sentence, re.I)
        closing = kind == "shut" or kind == "act" and "clos" in match[0].lower()
        if closing and last_close is not None:  # the record of the conversation and a fresh look, not only this request
            status, target = last_close
            if status != "ok":
                return "shut"
            if _open_window(target):
                if req is not None:
                    req.still_open = target
                return "there"
            if (words or (req.words if req is not None else "")).rstrip().endswith("?") \
                    and not any(name in _HOW["clos"] for name, _status in acts):
                continue  # asked about an earlier close: the record says it worked and the window is gone
        if kind == "shut":
            backed = _backed(_HOW["clos"], acts, past, asked_past)
        elif kind != "act":
            backed = _backed(_DOERS[kind], acts, past)
        elif match[0].lower().strip(" .!").endswith("done"):  # "Done." is about the job in hand: its newest action worked
            backed = bool(acts) and acts[-1][1] == "ok"
        else:
            backed = _backed(next((tools for verb, tools in _HOW.items() if verb in match[0].lower()), None), acts, past, asked_past, bool(_BUT_FAILED.search(sentence)))
        if not backed or (kind == "act" and _misnamed(req, sentence)):
            return kind
        # WHY a second look: "your name is typed, and it has been closed" is two claims, and only the first was checked
        if kind != "shut" and (shut := _SHUT.search(sentence)) and not _NOT.search(sentence[:shut.end()]) \
                and not _backed(_HOW["clos"], acts, past, asked_past):
            return "shut"
    return ""


def line(req, kind: str) -> str:
    """What is said instead of an unbacked claim: what failed, when something did."""
    if kind == "shut" and last_close is not None and last_close[0] != "ok" and _open_window(last_close[1]):
        return f"{last_close[1].capitalize()} is still open."
    if kind == "there":
        return f"{req.still_open} is still open." if req is not None and req.still_open else UNSURE
    if kind not in ("later", "play") and req is not None:
        for name, result in reversed(req.results):
            if name not in _LOOKING and result.status in ("failed", "partial", "refused", "unconfirmed"):
                return result.say
    if kind in ("act", "shut") and req is not None and all(name in _LOOKING for name, _result in req.results):
        return NOT_DONE  # only looked: "I tried" would not be true either
    return LINES[kind]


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
            kept.append(line(req, kind))
    return " ".join(kept)


def asks_write(words: str) -> bool:
    """True when what you said asks for something to be saved, removed, sent or done later: his answer is then checked whole."""
    return bool(_ASKS_WRITE.search(words or "") or _ASKS_LATER.search(words or ""))
