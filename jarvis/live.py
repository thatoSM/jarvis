"""Online ears and brain in one: the Gemini Live API (free tier) hears you AND answers, in one streaming connection.

How a wake-word conversation goes in this mode:
    "hey jarvis" (heard on your PC by openWakeWord, as before)
      -> your mic audio streams to Gemini Live  -> Gemini speaks the answer (we play its audio)
      -> Gemini may call our tools (the same ALL_TOOLS, so the same @destructive yes/no guard runs here)
      -> after the answer the line stays open for FOLLOWUP_SECONDS (no wake word), then it closes.
Anything that goes wrong BEFORE Gemini answers (no internet, bad key, model name retired, quota) raises LiveUnavailable
and VoiceLoop falls back to the normal Whisper + Gemini-text/Ollama path for that request. Nothing is lost.

Privacy: the mic audio of a conversation goes to Google. On the free tier Google may use it to improve its products
(see README). The wake word itself is still detected locally: nothing is streamed while he is idle."""
import asyncio
import concurrent.futures
import difflib
from collections import deque
import json
import queue
import re
import threading
import time
import unicodedata
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from . import camera, camsight, chesspage, config, confirm, figures, geminilog, hud, intent, interruptlog, look, memory, mistakes, myrules, quiet, reader, sight, speakerid, status, stopflag, thinking, trace
from . import echo as echomod
from . import ack, checkpoint, connectivity, conversation, features, request, screenread, stages, turnlog
from . import claims as claims_check
from . import games, heardnames, hearing, identity, names, winfocus
from . import result as res
from .checkpoint import NO_ANSWER, _COORDS, _PLAN, _PREAMBLE, _TOOL_NAMES
from .request import Request, failed
from .gain import AutoGain
from .tool_schema import to_ollama_tool
from .browser import agent as web_agent
from .browser import guard as browser_guard
from .browser import lookup as web_lookup
from . import solver
from .tools import ALL_TOOLS, pc
from .voiceloop import State, VoiceLoop

SEND_RATE = 16000  # Live API input: 16-bit PCM, 16 kHz, mono
RECV_RATE = 24000  # Live API output: 16-bit PCM, 24 kHz, mono


def _norm(text):
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower()).split())


def soft_tick(rate=24000):
    """A short, quiet two-note "still working" sound as 16-bit PCM (instead of a second voice saying it)."""
    out = []
    for freq in (520.0, 660.0):
        n = int(rate * 0.09)
        t = np.arange(n) / rate
        env = np.minimum(1.0, np.minimum(t / 0.01, (n / rate - t) / 0.03))
        out.append((np.sin(2 * np.pi * freq * t) * env * 0.10 * 32767).astype(np.int16))
        out.append(np.zeros(int(rate * 0.04), dtype=np.int16))
    return np.concatenate(out).tobytes()


BROKE = "The connection dropped, so I may not have finished; check what was done and ask me again."
_REST = ('This is a message from the PC, not from the user. The connection dropped while you were answering. The user had asked: "{asked}". '
         'You had already said: "{said}". Say only the rest of that answer, now. Do not start again and do not mention this message.')


# Tools that only read: running one twice changes nothing. Everything else is never run again after a dropped connection.
REPEATABLE = request.READS  # safe to run again after a dropped line
ALREADY_RUN = ("Not run again: this was already started before the connection dropped, so it may be done. "
               "Tell the user in one sentence and ask them to check.")
LATE_END_SECONDS = 10.0  # how long after your words the model's "end" still counts as being about them
ACTION_MEMORY = 60.0  # seconds an action counts as "may just have happened" when the line is replaced
CONNECT_TIMEOUT = 4.0  # a working line answers in about 1 s
RESUME_LIMIT = 5.0  # seconds spent on resuming the old session; then one new session is tried, then this PC takes over
CLEAR_SPEECH_PROB, CLEAR_SPEECH_SECONDS, PHRASE_END_SECONDS = 0.8, 0.5, 0.6
SILENT_RECONNECTS = 2  # per conversation
ERROR_RECONNECTS = 3
BATCH_SETTLE = 0.12  # seconds to wait for more tool calls of the same request before handing the results back together
ACK_SECONDS = 1.6  # "On it." while the tools run: this much of his voice, once
CUE_AFTER, CUE_LATEST = 0.7, 3.0  # the "heard you" tick comes within a second of your last word, or not at all
ACK_AFTER = 1.5  # an answer not started this long after your words, with a job running: the saved "On it."
ACK_QUIET = 1.2  # you asked for a lookup and have been quiet this long: no need to wait for the tool call
# these always take longer than ACK_AFTER: "On it." as soon as they are called
SLOW_TOOLS = {"web_lookup", "web_task", "web_research", "web_play", "web_search", "wikipedia_lookup", "search_studystash", "pc_read_screen", "internet_speed", "pc_run_skill"}
# never "On it." for these, however long they take
QUICK_TOOLS = {"read_clipboard", "copy_to_clipboard", "open_app", "open_file", "find_file", "open_website", "get_time", "set_timer", "list_timers", "cancel_timer", "system_action",
               "add_note", "list_notes", "search_notes", "remember_fact", "stockfish", "camera_watch", "recall_facts", "offline_help", conversation.NAME,
               "tell_when_appears", "close_when_appears", "stop_watching_windows", "quiet_mode"}
HOLD_MAX = 1.0  # an answer after an action plays once Google says he has written all of it; this long at most when that never comes
RELAY_WAIT = 3.0  # seconds Gemini has to start saying a line we hand it, before the local voice says it
FRAGMENT_WAIT = 3.0  # how long half an "On it." waits for its other half
QUIET_EARLY, TEXT_EARLY = 0.5, 0.25  # mic quiet this long and the transcript still this long: a command need not wait the full settle
STILL_TALKING = 0.3  # a voice this recent: you have not finished ("open YouTube ... and search cats")
ALREADY_DONE = "Already done by the PC. Say nothing."
AHEAD_AFTER, AHEAD_EVERY = 1.0, 0.7  # you have talked this long: this PC listens to the first part of the sentence, and again after this long
SPEAKING_GRACE, SPEAKING_HOLD_MAX = 4.0, 20.0  # seconds of quiet before closing (you may pause to think); the most talk can delay it
PAUSE_HOLD_MAX = 2.0  # seconds his answer waits at most for you to go quiet (a TV must not hold it for ever)
CHECK_AFTER, CHECK_ANYWAY = 0.5, 3.0  # words are checked on this PC once they stop, or after this long if they do not
_RELAY = 'This is a message from the PC, not from the user. Say exactly this to the user in your normal voice, and nothing else: "{line}"'
# a claim with nothing run behind it: asked once more, for the job itself or for a reply that claims nothing
_NO_CLAIM = ("This is a message from the PC, not from the user. Your last reply said something was done, but no tool ran, so it was "
             "not said. If the user asked for something to be done, call the tool now. If they only made a remark, answer it in one "
             "short sentence that claims nothing.")
# Google sometimes stops in the middle of a sentence. He is then told, once, to finish it.
_FINISH = ('This is a message from the PC, not from the user. Your last answer stopped half way, after: "{tail}". Say only the rest of '
           'that sentence, now, and nothing else. Do not start again and do not mention this message.')
_DANGLING = {"and", "but", "or", "so", "the", "a", "an", "to", "of", "with", "because", "if", "my", "your", "um", "uh"}


def sentence_done(words: str) -> bool:
    """Google wrote a full stop or a question mark and the last word can end a sentence."""
    words = (words or "").rstrip()
    if not re.search(r"[.?!][\"')\]]*$", words) or words.endswith(("..", "\u2026")):
        return False
    last = re.findall(r"[a-z']+", words.lower())
    return not last or last[-1] not in _DANGLING


_WHOLE = re.compile(r"[.!?\u2026][\"')\]]*$")


def half_way(text: str, interrupted: bool, generated: bool) -> bool:
    """A reply that ends without finishing. `generated`: Google said it had written all of it."""
    words = (text or "").strip()
    if len(words.split()) < 3 or _WHOLE.search(words) or _PREAMBLE.match(words):
        return False
    return interrupted or words.endswith((",", ";", ":", "-", "\u2014")) or not generated


# tool names and plans ("I'll use the window tool") are never for your ears
# tools after which the answer is checked whole before you hear it, although they change nothing
_CHECK_FIRST = ("get_time", "pc_look", "pc_wait_for")
HOLD_FAILED = 8.0  # the same, when a sentence that must be checked whole stops in the middle
OPEN_GRACE = 5.0  # seconds waited when your words stop on a word that cannot end them
_OPEN_END = re.compile(r"\b(?:the|a|an|my|your|to)\s*[.\u2026]*\s*$", re.I)
TOOL_WAIT = 3.0  # "On it." and no tool call this long after: Gemini is prompted, once
_PROMISE = re.compile(r"\b(on it|one moment|just a (?:moment|second|sec))\b", re.I)
_NUDGE = ("This is a message from the PC, not from the user. You said you were on it but called no tool, so nothing has happened. "
          "Call the tool now for what the user asked. Do not say anything first.")
# "I am navigating to their latest video." and the turn ends there: a next step announced and never taken
_TRY = ("This is a message from the PC, not from the user. The job is not done, and you stopped or left a step to the user. Do it "
        "yourself now, another way: use a different tool from the one that failed (web_open, web_find, web_click, open_website, pc_steps, "
        "pc_use, windows_search). Never ask the user to do a step you can do. A risky action still asks yes or no through its own tool. "
        "Check the result, then say in one short sentence how it went and what you tried. Do not say anything before calling the tool.")
NOT_DONE_EITHER = "I could not finish that, sorry."
# another way to answer a question is only another look (_run_tool refuses everything else)
_LOOK_AGAIN = ("This is a message from the PC, not from the user. The user asked a question and you have not answered it. Only look: do not "
               "open, click, type or switch anything. Read once more with the tool that failed, or answer from the pictures of the screen "
               "you have already been sent. If you still cannot see it, say in one short sentence why.")
NOT_SEEN_EITHER = "I could not see that, sorry."
BUSY_EYES = "Google was busy, so I could not read it."
# what can bring a window forward or act: never for a question while a game is in front
_OPENS = {"pc_steps", "pc_use", "open_app", "open_website", "web_open", "web_task", "windows_search", "system_action", "pc_tabs"}
# judged by what ran, not by how he worded it: he looked or searched, then talked as if the job was over (29 December)
_ACT = ("This is a message from the PC, not from the user. What the user asked for is NOT done: you have only looked or searched, or the "
        "action failed. Do it now with a tool that ACTS and that you have not tried for this (pc_use, pc_click, pc_open_link, open_website, "
        "open_app, windows_search, pc_steps, web_lookup), using what you have already seen. A risky action still asks yes or no through "
        "its own tool. Then say in one short sentence how it went. Do not say anything before calling the tool.")
_SOLVE = "solve"  # not a prompt for Google: the PC works the job itself (jarvis/solver.py)
_COMMANDS = re.compile(r"\b(?:command|terminal|powershell|shut ?down|restart)\b", re.I)
_FIND_PAGE = re.compile(r"^\W*(?:\w+\W+){0,4}?(?:find|show) me\b", re.I)  # "find me the page": reading it with web_lookup does that


def _not_done(req, words: str) -> bool:
    """You asked for an action, or one failed, and no action tool has worked. A time-out or a pending yes/no is not "not done"."""
    if myrules.asks_for(words) or _COMMANDS.search(words):  # WHY: never send him on towards a delete, a send, a buy or a command
        return False
    if checkpoint.is_question(words):  # there is nothing to get done: another way would be acting on a question
        return False
    acts = [(name, res.of(result)) for name, result in req.results if name not in request.LOOKS]
    if any(result.status in (res.OK, res.UNCONFIRMED, res.ASKED) for _name, result in acts):
        return False
    if _FIND_PAGE.search(words) and any(n in ("web_lookup", "web_research") and res.of(r).status == res.OK for n, r in req.results):
        return False
    return checkpoint.asks_to_do(words) or any(result.reason not in request.NOT_A_FAILURE for _name, result in acts)
_PRESSES = ("pc_click", "pc_use", "web_click")
_HANDED_BACK = re.compile(r"\b(?:please (?:select|click|choose|pick|play|press|search|open)|you(?:'ll| will) (?:need|have) to|"
                          r"(?:you (?:can|could)(?: now)?|for you to) (?:select|click|choose|pick|play|press|search))\b", re.I)
_CANNOT = re.compile(r"\b(?:cannot|can't|could not|couldn't|unable|failed|not able|unavailable|not available)\b", re.I)
_ONLY_YOURS = re.compile(r"password|sign(?:ing)? in|log(?:ging)? in|verification|captcha|\bpay", re.I)  # steps that are yours alone
_GOOGLE_BUSY = re.compile(r"\b50[34]\b|UNAVAILABLE|overloaded|high demand", re.I)
_HOW_TO = re.compile(r"\bhow\b|\bshow me\b|\bteach\b", re.I)


def _broke(req) -> bool:
    """A tool failed and no action has worked since. A time-out is not counted: it may have happened, and is not done twice."""
    for name, result in reversed(req.results):
        result = res.of(result)
        if name not in request.LOOKS and result.status == res.OK:
            return False
        if result.status in (res.FAILED, res.PARTIAL) and result.reason not in request.NOT_A_FAILURE:
            return True
    return False


_STILL_DOING = re.compile(r"\bI(?:'m| am| will|'ll)(?: now)? (?:going to |about to )?(?:navigat|go(?:ing)?\b|head|look|search|click|select|find)"
                          r"[^.?!]*[.!]?\s*$", re.I)
_FINISH_IT = ("This is a message from the PC, not from the user. You announced a next step and called no more tools, "
              "so that step has not happened. Call the tool for it now. If it is already done, call nothing. Do not say anything first.")
NOT_FINISHED = "I stopped before finishing that. Please ask me again."
_READ_IT = ("This is a message from the PC, not from the user. You answered about the screen without looking at it, so nothing you said was "
            "played. What is there now is new: call pc_read_screen with the user's question. Do not say anything first.")
NOT_LOOKED = "I did not get a look at your screen. Please ask me again."
_CLICK_IT = ("This is a message from the PC, not from the user. The user asked you to CLICK something, and you have only looked: nothing you "
             "said was played. Click it now with pc_use or pc_click. Do not say anything first.")
NOT_CLICKED = "I did not click it. Please ask me again."
_CLICK_ASKED = re.compile(r"^\W*(?:(?:please|now|jarvis|can you|could you)\W+)*(?:click|tap)\b|\bclick (?:the|on) ", re.I)
_LOOK_THROUGH = ("This is a message from the PC, not from the user. The camera has only just come on and you answered without looking through it, so "
                 "nothing you said was played. Call camera_look with the user's question. Do not say anything first.")
NOT_SEEN = "I did not get a look through the camera. Please ask me again."
_THE_SCREEN = re.compile(r"\b(?:screen|window|page)\b", re.I)
DID_NOTHING = "I said I was on it, but I did not actually do anything. Please ask me again."
_CALL_IT = ("This is a message from the PC, not from the user. You asked the user for permission yourself and called no action tool, so "
            "nothing has happened. Call the tool now for what the user asked: it asks the user yes or no itself when that is needed. "
            "Do not ask in words and do not say anything first.")
ONLY_ASKED = "I did not do it. Please ask me again."
NO_ANSWER_SECONDS = 4.0  # results handed back and nothing heard for this long: say the outcome ourselves


def describe(err):
    """The real code and text of a connection error ("APIError" alone says nothing)."""
    err = err.__cause__ or err  # LiveUnavailable wraps what the SDK raised
    code = (getattr(err, "code", None) or getattr(err, "status_code", None)
            or getattr(getattr(err, "rcvd", None), "code", None))
    return f"{type(err).__name__}{f' (code {code})' if code else ''}: {str(err)[:300]}"


class LiveUnavailable(Exception):
    """Live could not give an answer (nothing was said to the user yet): use the Whisper path instead."""


# ---------- tools ----------
def function_declarations(tools=None):
    """Our plain Python tools as Live function declarations (same names, docs and arguments Gemini already knows)."""
    out = []
    for fn in tools or ALL_TOOLS:
        spec = to_ollama_tool(fn)["function"]
        decl = {"name": spec["name"], "description": identity.show(spec["description"])}
        props = spec["parameters"]["properties"]
        if props:  # Gemini rejects an object schema with no properties
            decl["parameters"] = {
                "type": "OBJECT",
                "properties": {k: {**v, "type": v["type"].upper(),
                                   **({"items": {"type": v["items"]["type"].upper()}} if "items" in v else {})} for k, v in props.items()},
                "required": spec["parameters"]["required"],
            }
        out.append(decl)
    return out


NAMED_TOOLS = {"open_app": "app_name", "windows_search": "query"}  # tools that act on a name you said
PC_TOOL_NAMES = {"open_app", "open_website"}  # plus everything that starts with pc_: these are "a PC task"


def _said_again(new: str, told: str) -> bool:
    """`new` is the start of the line we already had said (four words or more)."""
    words = re.findall(r"[a-z0-9']+", new.lower())
    return len(words) >= 4 and " ".join(re.findall(r"[a-z0-9']+", told.lower())).startswith(" ".join(words))


def is_pc_tool(name):
    return name.startswith("pc_") or name in PC_TOOL_NAMES


def _in_front() -> str:
    """The app and page in front when you woke him (the window's title only; never a password or bank page's)."""
    title = sight.foreground_title().strip()
    if not title or sight.is_sensitive(title):
        return ""
    return f"\nThe window in front when the user woke you: {chesspage.without_board(title)[:120]!r}. 'This', 'here' and 'the page' mean that."


_ONE_OPEN = re.compile(r"^\W*(?:(?:hey )?jarvis\W+)?(?:(?:please|can you|could you) )*open (?:up )?(?!.*(?:\b(?:and|then|after|it|that|this|new)\b|[,;]))"
                       r"[\w '+-]{2,40}?(?: for me| please)*\W*$", re.I)


def _one_proven_step(req) -> str:
    """The line for "open X" once the one thing it took is proven in code, else ""."""
    if len(req.results) != 1 or req.spoken or not _ONE_OPEN.match(req.words):
        return ""
    name, result = req.results[0]
    if name == "open_app" and result.reason == "not_found":
        return result.say  # there is no such app: that is the answer
    return result.say if name in ("open_app", "open_website") and result.status == res.OK and result.checked else ""


def _only_my_name(words: str) -> bool:
    """One lone word that sounds like his name ("Avis"): he is being called, not told to do anything."""
    said = re.findall(r"[a-z]+", (words or "").lower())
    return len(said) == 1 and any(difflib.SequenceMatcher(None, said[0], name).ratio() >= 0.75
                                  for name in ("jarvis", identity.name().lower()))


_ENDS_A_JOB = request.FINAL_REFUSALS | {"page_order", "secret", "safety_rule", "cancelled", "paused", "only_look", "game"}


def _foreign(text: str) -> bool:
    """Letters from another alphabet than yours (Japanese, Arabic, Cyrillic...)."""
    return any(c.isalpha() and not unicodedata.name(c, "").startswith("LATIN") for c in text or "")


def live_config(types, tools=None, handle=None, recap="", language=None):
    """The session setup. Audio out, transcripts both ways (for the log, the chat history and the yes/no read-back).
    Sessions with video are limited to 2 minutes unless context-window compression is on, and the connection itself is reset
    every ~10 min: so compression is always on and session resumption keeps the thread (`handle` = the last resume token)."""
    from .livevoices import speech_config
    extra = {"speech_config": sc} if (sc := speech_config(types, config.LIVE_VOICE)) is not None else {}  # no LIVE_VOICE = default voice
    return types.LiveConnectConfig(
        **extra,
        context_window_compression=types.ContextWindowCompressionConfig(sliding_window=types.SlidingWindow()),
        session_resumption=types.SessionResumptionConfig(handle=handle),
        media_resolution=types.MediaResolution.MEDIA_RESOLUTION_LOW,  # fewer tokens per picture: the free quota lasts longer
        response_modalities=["AUDIO"],
        system_instruction=config.system_prompt() + _in_front() + (
            " You are talking by voice: keep every answer to 1-3 short sentences. "
            "Never read out web addresses, symbols or lists; say the point in plain words.") + conversation.PROMPT + identity.show(recap),
        tools=[types.Tool(function_declarations=function_declarations([*(tools or ALL_TOOLS), conversation.conversation_control]))],
        input_audio_transcription=types.AudioTranscriptionConfig(**({"language_codes": [language]} if language else {})),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        # WHY: by default Google stops its answer at any sound it takes for speech (the TV). Only you stop him: "stop",
        # "hey jarvis" or Esc twice, all heard on this PC.
        realtime_input_config=types.RealtimeInputConfig(activity_handling="NO_INTERRUPTION", **_end_of_speech(types)),
    )


def _end_of_speech(types) -> dict:
    """How soon Google calls your turn finished (LIVE_END_SENSITIVITY, LIVE_SILENCE_MS in .env)."""
    wanted = {}
    if config.LIVE_END_SENSITIVITY in ("HIGH", "LOW"):
        wanted["end_of_speech_sensitivity"] = "END_SENSITIVITY_" + config.LIVE_END_SENSITIVITY
    if config.LIVE_SILENCE_MS > 0:
        wanted["silence_duration_ms"] = config.LIVE_SILENCE_MS
    detection = getattr(types, "AutomaticActivityDetection", None)
    return {"automatic_activity_detection": detection(**wanted)} if wanted and detection else {}


def thinking_setting(types, model: str):
    """The least thinking this model takes: 2.5 counts a budget, newer Live models a level. None = send nothing."""
    make = getattr(types, "ThinkingConfig", None)
    if config.LIVE_THINKING != "minimal" or make is None:
        return None
    return make(thinking_budget=0) if "2.5" in model else make(thinking_level="MINIMAL")


def reader_config(types):
    """The second connection that only reads our own lines, in the same voice (jarvis/reader.py)."""
    from .livevoices import speech_config
    extra = {"speech_config": sc} if (sc := speech_config(types, config.LIVE_VOICE)) is not None else {}
    return types.LiveConnectConfig(**extra, response_modalities=["AUDIO"], system_instruction=reader.SYSTEM,
                                   output_audio_transcription=types.AudioTranscriptionConfig())


def _sound(content):
    turn = getattr(content, "model_turn", None)
    return [p.inline_data.data for p in (turn.parts or []) if p.inline_data and p.inline_data.data] if turn is not None else []


# ---------- audio in / out ----------
class MicSource:
    """Reads the shared mic on a thread and hands 16-bit PCM bytes to `on_chunk`, lifted for this PC's own ears and as the mic
    gave them for Google. Frames are dropped while `muted()`. While he is `talking()` only your voice is handed on, with his
    taken out (`echo`, jarvis/echo.py); without that the mic would only hear himself, so the frames are dropped."""

    def __init__(self, mic, muted=lambda: False, gain=True, talking=lambda: False, echo=None):
        self.mic, self.muted, self.talking, self.echo = mic, muted, talking, echo
        self.auto_gain = AutoGain(block_seconds=0.128) if gain else None  # your mic is quiet: lift it like the wake model does
        self._stop = threading.Event()
        self._thread = None

    def start(self, on_chunk):
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, args=(on_chunk,), daemon=True, name="live-mic")
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)

    def _run(self, on_chunk):
        shut, loudest = 0.0, 0.0
        try:
            with self.mic.listen("int16") as stream:
                while not self._stop.is_set():
                    parts = [stream.read(512)[0].reshape(-1) for _ in range(4)]  # 4 x 32 ms = 128 ms per message
                    block, talking = np.concatenate(parts), self.talking()
                    lift = self.auto_gain.gain if self.auto_gain is not None else 1.0
                    yours = self.echo.feed(block, talking, lift) if self.echo is not None else ([] if talking else None)
                    if self.muted():
                        continue
                    # WHY: a sentence said into a shut mic left no trace in any log (2 January). The level shows if it may have been you.
                    if talking and not yours:
                        shut, loudest = shut + len(block) / SEND_RATE, max(loudest, float(np.abs(block).mean()) / 32768.0)
                    elif shut:
                        if loudest > config.LIVE_VOICE_LEVEL:
                            print(f"(live: the mic was shut for {shut:.1f} s while he talked, and heard sound up to {loudest:.3f})")
                        shut, loudest = 0.0, 0.0
                    for raw in [block] if yours is None else yours:
                        loud = self.auto_gain.apply(raw) if self.auto_gain is not None else raw
                        on_chunk(loud.astype(np.int16).tobytes(), raw.astype(np.int16).tobytes())
        except Exception as err:  # unplugged mic: the watchdog ends the conversation
            print(f"(live: microphone stopped: {err})")


class Player:
    """Plays 24 kHz PCM from Gemini. `busy()` is true while audio is queued or playing."""

    def __init__(self):
        import sounddevice as sd
        self.on_sound = None  # (samples, rate) of every piece as it goes to the speakers: what the echo canceller takes out
        self._q = queue.Queue()
        self._playing = False
        self.level = 0.0  # loudness (0-1) of the piece playing now, for echo handling
        self._stream = sd.RawOutputStream(samplerate=RECV_RATE, channels=1, dtype="int16")
        self._stream.start()
        self._stop = threading.Event()
        threading.Thread(target=self._run, daemon=True, name="live-speaker").start()

    def write(self, pcm: bytes):
        self._q.put(pcm)

    def clear(self):
        try:
            while True:
                self._q.get_nowait()
        except queue.Empty:
            pass

    def busy(self):
        return self._playing or not self._q.empty()

    def close(self):
        self._stop.set()
        self.clear()
        try:
            self._stream.stop()
            self._stream.close()
        except Exception:
            pass

    def _run(self):
        while not self._stop.is_set():
            try:
                pcm = self._q.get(timeout=0.1)
            except queue.Empty:
                continue
            self._playing = True
            try:
                samples = quiet.silence(np.frombuffer(pcm, dtype=np.int16))
                self.level = float(np.sqrt(np.mean((samples / 32768.0) ** 2))) if len(samples) else 0.0
                look.now.voice(samples, RECV_RATE)
                for at in range(0, len(samples), RECV_RATE // 50):  # 20 ms at a time, so the canceller stays in step
                    piece = samples[at:at + RECV_RATE // 50]
                    if self.on_sound is not None:
                        self.on_sound(piece, RECV_RATE)
                    self._stream.write(piece.tobytes())
            except Exception:
                pass
            self._playing = False


# ---------- the conversation ----------
class _Convo:
    def __init__(self, clock):
        self.start = clock()
        self.user_text, self.model_text = "", ""
        self.cued_turn = -1  # the turn that has had its "heard you" tick
        self.own_words_at = float("-inf")  # when this PC's words last stood in for Google's
        self.answer_again = ""  # Google's second copy of your "no" to a question, as far as it has come
        self.cut_by_google = self.generated = self.finished_for_you = False
        self.request = None  # what you asked for: words, permission, tool calls, results, what was said (jarvis/request.py)
        self.acting = set()  # names of the tools called for it
        self.answered = False  # that request has had a finished turn or its results: your next words are a new one
        self.last_words = ""  # what you said in the exchange before this one ("On it." ends it while the tool is still running)
        self.naming, self.named = False, None  # the second hearing of a name is running; the words it has checked
        self.outbox = []  # tool results waiting to be handed back together
        self.action_lock = asyncio.Lock()  # actions on the PC run one at a time, in the order asked
        self.ack_bytes = 0  # how much "On it." has been played while tools ran
        self.acked = False
        self.talking_since = None  # you are in the middle of a sentence (your confirmed voice)
        self.ahead_at, self.ahead_done, self.ahead_busy = 0.0, set(), False  # what was already made ready for this sentence
        self.over = False  # your voice was in the microphone while he was talking
        self.headphones = False  # he cannot hear himself: nothing he hears is an echo
        self.held, self.held_text, self.held_since = [], "", None  # an answer after an action, not played yet
        self.held_at = float("-inf")  # when its last piece came
        self.releasing = False  # the held answer was let through: the rest of it plays as it comes
        self.repeat = False  # this answer repeats one already given: drop the rest of it
        self.answer_due = None  # when to say the outcome ourselves if he says nothing
        self.owed_since = None  # when your last words came, until something is heard
        self.truth = None  # a line waiting to be handed to Gemini to say (e.g. what really happened)
        self.truth_at = None
        self.told = ""  # the last line of ours that was said: Google saying it again is a second answer
        self.relay = None  # the line Gemini has been asked to say: {"line", "at", "started", "recorded"}
        self.truth_recorded = False  # the line is already in the log and history: saying it must not record it twice
        self.gate = _AckGate()  # half an "On it." waits here for its other half
        self.promise_due = None  # "On it." was said with no tool call: when to act on that
        self.nudged = False  # Gemini has been prompted for the missing tool call
        self.cut_claim = False  # a sentence was blocked: its later pieces are dropped too
        self.ask_plain = False  # at the end of this turn, ask once for a reply with no claim
        self.plain_due = None  # that was asked: when the plain line is said instead
        self.owed = None  # (prompt, honest line, why) when it answered without the tool your words needed
        self.looking = None  # the request the solver is looking at now, its words held until it has
        self.asked_himself = False  # the turn ending now asked you for permission in words, with no action tool called
        self.prompted = False  # he has been prompted for that once since you last spoke
        self.screen_seen = False  # a screen tool ran in this conversation: he knows positions, so answers are checked whole
        self.got_anything = False  # any transcript or audio came back: from now on a failure is not a fallback case
        self.audio_seen = False
        self.deadline = self.start + config.LIVE_NO_SPEECH_SECONDS  # nobody speaks after the wake word: close
        self.tool_running = False
        self.tools_active = 0  # tool-call tasks in flight (a new call can arrive while an old one still runs)
        self.tool_tasks = set()  # kept so the conversation can cancel them at the end
        self.checks = set()  # this PC listening back to what Google wrote down
        self.pc_running = False  # a pc_* / open_* tool is running: sight (screen pictures) is on
        self.pc_last_end = float("-inf")
        self.camera = None  # the webcam watcher of this conversation (jarvis/camsight.py)
        self.camera_asked = False  # your words in this turn are about what the camera sees
        self.sight = None  # the screen watcher of this conversation (jarvis/sight.py)
        self.screen_asked = False
        self.session = self.cm = None  # the live connection (swapped by a resumption reconnect)
        self.handle = None  # last session-resumption token from Google
        self.reconnect = False  # the connection is being replaced
        self.reconnects = 0
        self.lost = None  # why the connection has to be replaced (set by the sender, the receiver or the silence watch)
        self.failures = 0  # replacements caused by an error (Google's routine go_away does not count)
        self.generation = 0  # goes up with every new connection
        self.actions = []  # (time, tool, arguments) of every tool that changed something
        self.turn_actions = 0  # ...and how many of them belong to the exchange that is not finished yet
        self.blocked = set()  # (tool, arguments) that must not run again
        self.block_all = False  # the line dropped half way through a PC task: nothing acts until you speak again
        self.messages = 0  # messages received from Google
        self.phrase_at = None  # mic thread: clear speech began here and Google has not reacted yet
        self.phrase_messages = 0
        self.phrase_ended = None
        self.phrase_voiced = self.phrase_quiet = 0.0
        self.silent_reconnects = 0
        self.silent_messages = -1  # messages seen when the last silence reconnect was made
        self.called = False  # "hey jarvis" while he was quiet: restart the countdown
        self.last_tool_end = float("-inf")  # LIVE_MAX_SECONDS only counts once no tool has run for LIVE_TASK_GRACE
        self.handled_stop = 0.0  # stopflag.stopped_at() of the last stop we acted on (cleared the audio for)
        self.drop_audio = False  # after a stop: Gemini's rest of the old answer is thrown away
        self.bye_due = self.bye_said = False  # you said goodbye: one answer is coming; it has been given
        self.stray = False  # what was heard was not said to him (a video): nothing is said and the line closes
        self.bye_heard = False  # something was said after the ending began
        self.game_refused = False  # chess help was swapped for the refusal: nothing more of that answer
        self.text_at_stop = 0  # len(user_text) when the stop came: what you say after it is the new instruction
        self.last_user_text_at = None
        self.first_audio_at = None
        self.exchanges = 0
        self.error = None
        self.done = False
        self.turn_done = False  # Google finished SENDING the answer (turn_complete); it may still be playing for many seconds
        self.quiet_since = None  # when playback really ended after that
        self.last_voice_at = float("-inf")  # last mic block that sounded like speech (seen locally, no transcript needed)
        # for the closing line, since his voice last played: loudest mic block, when the mic reopened, the boost then
        self.loudest, self.mic_open_at, self.mic_last_at, self.boost = 0.0, 0.0, float("-inf"), 1.0
        self.held_for_speech = None  # since when talk has been keeping a line open that was due to close
        self.locked, self.source = False, None  # your voiceprint is used on this line; the microphone's reader
        self.spoke_at = float("-inf")  # the same, as judged by the voice detector: it hears a quiet mic too
        self.play_end = float("-inf")  # clock time when the audio queued so far has finished playing (estimated from its length)
        self.last_chunk_start = float("-inf")  # when the newest audio chunk starts playing: its words are shown then
        self.caption_queue = []  # (show_at, spoken text so far): Gemini's text arrives before the voice, the bar waits for the voice
        self.local_due = None  # when the transcript has settled and may be tried as a local command
        self.local_from = 0  # user_text[local_from:] is the utterance not yet handled locally
        self.local_handled = False  # this turn was done by us: Gemini's own answer and tool calls are dropped
        self.claimed = False  # the PC took these words: until you say something new, nothing of Gemini's runs or is heard
        self.claimed_at = float("-inf")
        self.local_running = False
        self.pc_hold = False  # sound is held until we know whether these words are for this PC
        self.lines = 0  # lines of ours waiting to be read or being read
        self.stage = None  # timings of the request in hand (jarvis/stages.py)
        self.local_answer = ""
        # the follow-up window counts from speech this PC's own ears confirmed (only when there are ears: self.transcribe)
        self.window_from = clock()
        self.turn_from = clock()  # when the exchange in hand began
        self.again = []  # what a new connection must be sent first: your unanswered words
        self.real = True  # the exchange in hand: True confirmed, False no words heard, None not checked yet
        self.turn_confirmed = False
        self.checked_len = 0
        self.turn_no = 0
        self.unchecked_since = None
        self.confirming = False
        self.busy_before = False
        self.playing_real = None
        self.phrase_ok = False  # this PC heard words in the sentence Google never answered
        self.ending = False  # the model judged you are done: say goodbye, wait a moment, close
        self.ending_at = 0.0
        self.window = None  # seconds the model chose to keep listening
        self.control_turn = 0  # the turn that choice was made in: your next words undo it
        self.shorter = False
        self.decision = ""  # what the model decided about this turn
        self.job_said = (None, "")  # (turn, your words) the newest tool was called for
        self.finished, self.local_turn = ("", 0.0, -1), -1  # (your words, when, turn) of the last turn that was only talk
        self.end_asked = None  # turn in which the model asked to end before your words for it had arrived
        self.answering_here = False  # this PC is writing the answer Google has not given yet
        self.why_closed = ""
        self.judging = False  # "is the user ending the conversation?" is being asked
        self.mute = False  # a new connection and you have said nothing: what he says on it is not played
        self.job = None  # the web_task running now (one at a time)
        self.waiting = []  # sound held because you may only have paused
        self.waiting_since = 0.0
        self.waiting_turn = 0
        self.own_ack = False  # he is saying "On it." himself: none of it is played
        self.job_started = 0.0  # when the request in hand was asked for
        self.acked_clip = False  # the recorded "On it." has been played for the request in hand
        self.answer = _Answer()  # the answer arriving now
        self.keep_local = 0  # turn_complete messages still to come from a cut answer while we are replaying it


END_PHRASES = ("that's all", "thats all", "that is all", "that will be all", "goodbye jarvis", "good bye jarvis")


def idle_seconds():
    """How long the line stays open in silence. FOLLOWUP_SECONDS changed in .env (or a test) wins; the default is 30 s."""
    return config.LIVE_FOLLOWUP_SECONDS if config.FOLLOWUP_SECONDS == config.FOLLOWUP_DEFAULT else config.FOLLOWUP_SECONDS


_RESUME = re.compile(r"^\W*(?:(?:hey|okay|ok|yes|please|jarvis)\W+)*(?:continue|carry on|go on|keep going|i'?m waiting|i am waiting)(?:\W+(?:please|jarvis))*\W*$", re.I)
RESUME_WITHIN = 120.0  # seconds after a cut during which "continue" means that answer


class _Job:
    """One web_task: it can be replaced by a newer request, or carry on after the line has closed."""

    def __init__(self, req, words, started):
        self.req, self.words, self.started = req, words, started
        self.cancel = threading.Event()  # nobody waits for it: it must stop acting (too slow, or replaced)
        self.replaced = False  # a newer request took its place: it never speaks
        self.detached = False  # the line closed: it speaks for itself when it ends


class _AckGate:
    """Holds back the start of an answer until it cannot be half of "On it.": Google can split those two words over several
    messages, even over two turns, and whatever came between used to swallow one half. Both go on together, or neither."""

    def __init__(self):
        self.clear()

    def clear(self):
        self.text, self.audio, self.since, self.open = "", [], None, False
        self.sounded = False  # sound went ahead of its words: if they turn out to be "On it.", the rest of it must play too

    def feed(self, text, audio, now):
        """(text, audio) that may go on now."""
        if self.open:
            return text, audio
        if not text and not self.text:
            self.sounded = self.sounded or bool(audio)
            return "", audio  # sound with no words yet is never delayed
        if _norm(self.text) == "on" and text and not _norm(self.text + text).startswith("on it"):
            if _norm(text).startswith(("it", "on")):
                self.text, self.audio = "", []  # a second start: the first half is dropped
            elif not text.startswith(" "):
                self.text, self.audio = "", []  # a new sentence: that "On" never got its "it"
        self.text += text
        self.audio += audio
        if self.since is None and self.text:
            self.since = now
        if not self.text or _norm(self.text) in ("o", "on", "on i", "i", "it"):
            return "", []
        return self.flush()

    def flush(self):
        out = self.text, self.audio
        self.text, self.audio, self.since, self.open = "", [], None, True
        return out

    def due(self, now):
        """A lone half that has waited long enough is thrown away."""
        if self.since is not None and now - self.since >= FRAGMENT_WAIT:
            self.clear()

    def end_turn(self):
        """turn_complete: (text, audio) still to go on. A lone "On" waits for the next turn; a lone "it." is dropped."""
        words, out = _norm(self.text), ("", [])
        if words == "on":
            self.open = False
            return out
        if words not in ("it", "i", "o", "on i"):  # includes "": nothing held
            out = self.text, self.audio
        self.clear()
        return out


class _Answer:
    """One spoken answer, kept so that a cut one can be said again from the start of its sentence."""

    def __init__(self):
        self.audio, self.text, self.started, self.ends, self.complete = bytearray(), "", None, float("-inf"), False


def sentence_restart(audio: bytes, text: str, heard_seconds: float):
    """(audio, text) from the start of the sentence that was being said `heard_seconds` into the answer. Where a sentence starts
    in the audio is estimated from its share of the letters, then moved to the quietest spot close by (the pause)."""
    total = len(audio) / (2.0 * RECV_RATE)
    if total <= 0 or not text.strip():
        return bytes(audio), text
    at = int(len(text) * min(1.0, heard_seconds / total))
    starts = [0] + [m.end() for m in re.finditer(r"[.!?]+\s+", text)]
    start = max(s for s in starts if s <= at)
    if start == 0:
        return bytes(audio), text
    samples = np.frombuffer(bytes(audio[: len(audio) // 2 * 2]), dtype=np.int16).astype(np.float32)
    step = RECV_RATE // 20  # 50 ms
    guess = int(len(samples) * start / len(text))
    spots = range(max(0, guess - int(1.5 * RECV_RATE)), min(len(samples) - step, guess + int(1.5 * RECV_RATE)), step)
    cut = min(spots, key=lambda i: (round(float(np.abs(samples[i:i + step]).mean()) / 50), abs(i - guess)), default=guess)
    return bytes(audio[cut * 2:]), text[start:]


def player_busy(player) -> bool:
    return player is not None and bool(player.busy())


def is_end_phrase(text):
    low = re.sub(r"[^a-z' ]", " ", (text or "").lower())
    return any(p in " ".join(low.split()) for p in END_PHRASES)


_PLAIN_BYE = re.compile(
    r"^\W*(?:(?:ok|okay|alright|right)\W+)?(?:that(?:'s| is|'ll be| will be) all|good ?bye|bye(?: bye)?)"
    r"(?:\W+(?:thank you|thanks|for now|jarvis))*\W*$", re.I)


_BYE_WORD = re.compile(r"\b(?:good ?bye|bye|good ?night|see you)\b", re.I)


def plain_goodbye(words):
    """A whole sentence that is nothing but a goodbye. WHY: with no free model left to ask, "That will be all" left the line open."""
    return bool(_PLAIN_BYE.match(words or ""))


def closing_words(words):
    """Your last sentence is nothing but a way to end: "Turn off.", "Shut down now.", "That will be all." """
    last = re.split(r"(?<=[.!?])\s+", (words or "").strip())[-1]
    return bool(last) and (request.dismissal(last) or plain_goodbye(last))


class LiveSession:
    """connect: a function(model, config) -> async context manager, normally client.aio.live.connect (tests pass a fake)."""

    def __init__(self, connect=None, source_factory=None, player_factory=None, clock=time.monotonic,
                 tools=None, models=None, probe=None, interrupt_factory=None, input_watcher_factory=None):
        self._connect, self._source_factory, self._player_factory = connect, source_factory, player_factory
        self.clock = clock
        self.tools = {f.__name__: f for f in (tools or ALL_TOOLS)}
        self.tool_list = tools
        self.models = models or list(dict.fromkeys(config.LIVE_MODELS))
        self.probe = probe
        # interrupt_factory(mic, on_stop) -> object with start()/stop(): the local "hey jarvis" detector (main.py builds it)
        self.interrupt_factory = interrupt_factory
        self.spoken_now = lambda: ""  # what he is saying right now (for the Whisper stop backup: his own words are not a stop)
        self.input_watcher_factory = input_watcher_factory  # main.py sets it: Esc twice + mouse pause (pynput, real desktop only)
        self.sure = None  # main.py sets it: the stricter second question before hanging up on the side check's word alone
        self.stop_reactions = []  # seconds from the stop request to "audio cleared": TESTING.md target < 0.5 s
        self.retry_delays = (1.0, 2.0, 4.0)  # after the first try to resume a dropped connection
        self.vad_factory = None  # main.py sets it: the local voice detector, to notice that Google hears nothing
        self.unheard_seconds = 5.0
        self.no_answer_seconds = NO_ANSWER_SECONDS
        self.language = config.LIVE_LANGUAGE
        self._history = deque(maxlen=4)  # (you, him): the recap for a fresh session
        self._down_until = 0.0
        self.net_check = None  # main.py sets it: a quick "is there internet?", asked while a conversation runs
        self.lost_internet = False

        self.ack_clip = b""  # "On it." in the Live voice, recorded once (jarvis/ack.py): played the moment a PC tool is called
        self._no_thinking = set()  # models that refused the thinking setting
        self._turn = None  # timings of the turn in hand (jarvis/turnlog.py)
        self.camera_factory = None  # main.py sets it: (send, notify) -> camsight.CamSight
        self.sight_factory = None  # main.py sets it: send -> Sight (the real screen grabber). None = no sight (tests, SIGHT=0)
        self.captions = None  # main.py sets it: the subtitle bar (jarvis/captions.py Captions). None = no subtitles
        self.judge = None  # main.py sets it: (your words, the last turns) -> are you ending the conversation? True, False or None
        self.local_handler = None  # main.py sets it: text -> spoken answer or None (jarvis/localcmd.try_local): done on the PC, no model
        self.transcribe = None  # main.py sets it: local Whisper, for the second hearing
        self._hearing_lock, self._heard_locally = threading.Lock(), (float("-inf"), None)
        self.tail = None  # a listener on the shared microphone, open since the wake word (voiceloop sets it)
        self._recent = deque(maxlen=94)  # about 12 s of the mic audio sent to Gemini (128 ms chunks)
        self._sent = deque(maxlen=240)  # the microphone audio of the exchange in hand, about 30 s, as meant for Google
        self.unanswered = []  # after a drop: the audio of the words nobody answered, for the PC to answer
        self._half_done = False  # ...with a PC task half way
        self.dropped = False  # the last conversation ended because Google went away, not because you were done
        self.carry_on = None  # time.monotonic() of the last turn this PC answered in a chat that Live must know when it is back
        self._last_answer = None  # the newest answer that started playing
        self._cut = None  # (answer, seconds heard, when) of the last answer you stopped
        self._spoken_text, self._spoken_until = "", float("-inf")  # his last finished answer, kept until 3 s after it has played
        self.local_speak = None  # main.py sets it: speaks a sentence with the local voice
        self.local_matcher = None  # main.py sets it (localcmd.matches): would the PC do these words? Looks only


        self.one_voice = False  # main.py sets it: our own lines are read by the Live voice, the local voice is the backup
        self._reader = None
        self._running = None  # (loop, conversation, say) of the conversation in progress
        self._reading = False  # one of our lines is being read: the main connection's sound is not played over it
        self._line_lock = None
        self._lines = set()  # the tasks reading (or waiting to read) one of our lines
        self.ahead = None  # main.py sets it: (quiet local hearing, words -> app to open now), see _start_early
        self.echo_factory = None  # main.py sets it: the echo canceller, so you can talk over him
        self._leaks = 0  # times his own words came back as yours although they were taken out
        self._local_talking = False  # the local voice is speaking: no Live sound plays
        self._local_lock = threading.Lock()
        self.local_log = []  # seconds from the end of your speech to the action (data/live-local.csv)
        self.model = None  # the model that last worked
        self._last_audio_end = 0.0
        self._local_busy = 0  # > 0 while the local voice (or the soft tick) is playing: the mic is shut
        self._said = []  # (time, normalised text) of what the local voice said; his own words must never come back as "You:"
        self._player = None
        self._asked = ("", float("-inf"))  # your last request that said what it wanted, and when
        self._job = None  # the newest job, also after its conversation has closed

    # --- his own voice: local speech and echo ---
    def say_local(self, text):
        """Speak with the local voice, mic shut for the whole time plus the usual tail (local_speak was NOT muting the mic before)."""
        if self.local_speak is None:
            return
        with self._local_lock:
            self._local_busy += 1
            self._local_talking = True
            self._said.append((self.clock(), _norm(text)))
            try:
                # WHY wait: one voice is finished before the other starts
                until = time.monotonic() + 20
                while self._player is not None and self._player.busy() and time.monotonic() < until:
                    time.sleep(0.05)
                self.local_speak(text)
            finally:
                self._local_talking = False
                self._local_busy -= 1
                self._last_audio_end = self.clock()

    # --- our own lines, in his voice ---
    def voice_level(self):
        player = self._player
        return getattr(player, "level", 0.0) if player is not None and player.busy() else 0.0

    def hush(self):
        """Drop the sound that is queued: you answered while he was still reading."""
        if self._player is not None:
            self._player.clear()

    def _show(self, text):
        self.captions.live_reply(text, _speaking_time(text))

    def announce(self, text):
        """Any thread: have `text` read by the Live voice. A future to wait on, or None (no conversation: speak it yourself)."""
        running = self._running
        if running is None or not self.one_voice or self._reader is None:
            return None
        loop, convo, say = running
        try:
            if asyncio.get_running_loop() is loop:
                return None  # waiting on the loop's own thread would hang it
        except RuntimeError:
            pass
        try:
            return asyncio.run_coroutine_threadsafe(self._line(convo, text, say, caption=True), loop)
        except RuntimeError:  # the conversation has just ended
            return None

    def _talked_over(self, convo, player, say):
        """You are saying something while he talks: he stops, and what he still had to say is dropped."""
        say("[live] you talked over him: he stops")
        look.now.counts["stops"] += 1
        now = self.clock()
        self._keep_cut(convo, now)
        for task in self._lines:
            task.cancel()
        self._lines.clear()
        player.clear()
        convo.drop_audio = not convo.answer.complete  # the rest of that answer may still be on its way
        convo.waiting, convo.caption_queue = [], []
        convo.gate.clear()
        convo.play_end = convo.last_chunk_start = float("-inf")
        self._last_audio_end = 0.0
        if self.captions is not None:
            self.captions.clear()

    def _cut_by_voice(self, convo, player, say):
        """Headphones: your voice while he talks stops him here, without waiting for Google to write your words down."""
        if player.busy() and not self._local_talking and not confirm.is_asking():
            self._talked_over(convo, player, say)

    def _keep_cut(self, convo, at):
        """Remember the answer you cut, so "continue" can start that sentence again."""
        last = self._last_answer
        if last is not None and last.started is not None and (last.ends > at or (last is convo.answer and not last.complete)):
            self._cut = (last, max(0.0, at - last.started), at)

    def _queue_line(self, convo, text, say):
        """On the loop: read `text` as a task of its own."""
        task = asyncio.get_running_loop().create_task(self._line(convo, text, say, caption=True))  # the subtitle always shows it
        convo.tool_tasks.add(task)
        task.add_done_callback(lambda t, c=convo: self._tool_task_done(t, c))

    async def _line(self, convo, text, say, caption=False):
        """Read one line in the Live voice; the local voice only when Google cannot or has not started in time."""
        self._lines.add(asyncio.current_task())
        asyncio.current_task().add_done_callback(self._lines.discard)
        convo.lines += 1
        convo.deadline = None
        before = stopflag.stopped_at()

        def stopped():  # a stop said after this line was asked for (an old stop must not swallow a timer)
            return stopflag.is_stopped() and stopflag.stopped_at() > before
        try:
            async with self._line_lock:
                if stopped():
                    return
                if caption and self.captions is not None:
                    self._show(text)  # the words show at once
                player = self._player
                # his own answer is finished first (a yes/no comes while a tool runs, when he is not answering)
                until = self.clock() + 20
                req = convo.request
                # WHY: a request that has had its answer drops Google's words, so there is no answer of Google's to wait for. This
                # waited for its turn to end, and "Closed the app window" was heard 9 s after it was written (2 January)
                muted = req is not None and req.final and not req.agreed
                while player.busy() or (not muted and not convo.tools_active and not convo.turn_done
                                        and convo.answer.started is not None and not convo.drop_audio):
                    if self.clock() > until:
                        break
                    await asyncio.sleep(0.05)
                self._reading = True
                self._said.append((self.clock(), _norm(text)))
                heard = []

                def play(data):
                    if stopped():
                        return
                    if not heard:
                        self._heard_sound(convo, say)
                    heard.append(data)
                    player.write(data)
                    if self._turn is not None:
                        self._turn["end"] = max(self._turn["end"] or 0.0, self.clock())
                    self._last_audio_end = self.clock()
                try:
                    if not stopped():
                        await self._reader.read(text, play, say)
                except reader.NotSaid as err:
                    if heard:
                        say(f"(live: reading stopped: {err})")
                    elif not confirm.is_asking() and (identity.voice() or await asyncio.to_thread(connectivity.reachable)):
                        say(f"(live: subtitles only: {err})")  # one voice: Piper is for when Google is out of reach
                        if self.captions is not None:
                            self._show(text)
                    else:
                        say(f"(live: the local voice reads it: {err})")
                        self._reading = False
                        if confirm.is_asking() and self.local_speak is None:
                            confirm.unheard()  # subtitles are not a question
                        await asyncio.to_thread(self.say_local, text)
                while player.busy() and not stopped():
                    await asyncio.sleep(0.05)
        finally:
            self._reading = False
            convo.lines -= 1
            self._last_audio_end = self.clock()
            if not convo.lines and not convo.tools_active:
                convo.turn_done, convo.quiet_since, convo.deadline = True, None, None

    def his_words(self, convo):
        """Everything he may be saying right now. Google finishes SENDING an answer long before it has been played, so the
        last answer counts until 3 s after playback really ended."""
        now = self.clock()
        if self._player is not None and self._spoken_text and now < self._spoken_until and self._player.busy():
            self._spoken_until = now + 3.0
        old = self._spoken_text if now < self._spoken_until else ""
        return f"{old} {convo.model_text}".strip()

    def soft_cue(self):
        """The quiet "still working" sound through the Live player (his one voice stays the only voice)."""
        if self._player is None:
            return
        self._local_busy += 1
        try:
            self._player.write(soft_tick())
            self._last_audio_end = self.clock()
        finally:
            t = threading.Timer(0.5, self._cue_done)
            t.daemon = True
            t.start()

    def _cue_done(self):
        self._local_busy = max(0, self._local_busy - 1)
        self._last_audio_end = self.clock()

    def is_echo(self, fragment, model_text=""):
        """True when `fragment` of a transcript is just his own words coming back through the mic."""
        words = _norm(fragment).split()
        if not words:
            return False
        now = self.clock()
        pool = [t for at, t in self._said if now - at < config.ECHO_MEMORY_SECONDS] + [_norm(model_text)]
        text = " ".join(words)
        near = now - self._last_audio_end < config.SPEAK_COOLDOWN + 1.5
        if len(words) == 1 and not near:
            return False  # a lone "yes" long after he spoke is you
        quiet = not (self._player is not None and self._player.busy()) and not self._local_talking and now - self._last_audio_end > 1.0
        if quiet and any(re.search(rf"\bsay(?: the words)? {re.escape(text)}\b", p) for p in pool if p):
            return False  # "Say turn on the camera": now you are saying it
        return any(f" {text} " in f" {p} " for p in pool if p)

    # --- is it worth trying? ---
    def available(self):
        if not config.LIVE_ENABLED or not config.GEMINI_API_KEY or self.clock() < self._down_until:
            return False
        if self.probe is not None:
            return bool(self.probe())
        from . import connectivity
        return connectivity.reachable()

    def mark_down(self, seconds=60):
        self._down_until = self.clock() + seconds

    def _echo(self, say):
        """The echo canceller, or None: then the microphone is shut while he talks, as before."""
        if self.echo_factory is None or self._leaks >= 2:
            return None
        try:
            return self.echo_factory()
        except Exception as err:
            say(f"(live: no echo canceller, so you cannot talk over him: {err})")
            return None

    def _connector(self):
        if self._connect:
            return self._connect
        from google import genai
        from google.genai import types
        from .genai_client import live_client
        self._client = live_client(genai, types)  # v1beta, kept on self, like GeminiBrain (a collected client closes)
        return self._client.aio.live.connect

    def _types(self):
        from google.genai import types
        return types

    # --- one conversation, blocking ---
    def converse(self, mic, prefix=None, say=print):
        """Wake word heard: talk with Gemini until the follow-up window closes. Returns the number of exchanges.
        Raises LiveUnavailable when nothing worked (the caller then uses the Whisper path)."""
        claims_check.forget()  # what he says he did is judged by this conversation only
        try:
            return asyncio.run(self._converse(mic, prefix or [], say))
        except LiveUnavailable as err:
            self.mark_down()
            geminilog.record("live", str(err))  # kept in data/gemini-failures.csv: why Live was skipped
            raise

    async def _open(self, cfg_factory, say):
        """Try the models in order until one connects. Only 'model not found / not supported' moves on to the next."""
        connector = self._connector()
        last = None
        for name in [self.model] if self.model else self.models:  # one model from the first conversation until you quit
            types = self._types()
            thought = thinking_setting(types, name) if name not in self._no_thinking else None

            def build():
                cfg = cfg_factory(self.language)
                if thought is not None:
                    cfg.thinking_config = thought
                return connector(model=name, config=cfg)
            try:
                while True:
                    cm = build()
                    try:
                        session = await asyncio.wait_for(cm.__aenter__(), CONNECT_TIMEOUT)
                        break
                    except Exception as err:
                        # WHY: a model that does not take a hint must not cost us Live
                        low = str(err).lower()
                        if thought is not None and ("thinking" in low or "invalid argument" in low):
                            say(f"(live: the thinking setting was not accepted, connecting without it: {str(err)[:100]})")
                            thought = None
                            self._no_thinking.add(name)
                        elif self.language and any(w in low for w in ("language", "invalid argument")):
                            say(f"(live: the language hint was not accepted, connecting without it: {str(err)[:100]})")
                            self.language = ""
                        else:
                            raise
            except Exception as err:
                last = err
                text = str(err).lower()
                # WHY quota / permission / billing too: Jarvis never enables billing. Without a model he uses Whisper for a minute, then tries again.
                if any(w in text for w in ("not found", "404", "not supported", "unsupported", "invalid argument", "quota",
                                           "429", "exhausted", "permission", "403", "billing", "free tier", "not available")):
                    say(f"(live: model {name} is not available: {str(err)[:120]})")
                    continue
                raise LiveUnavailable(f"could not connect: {describe(err)[:200]}") from err
            self.model = name
            say(f"[live] thinking: {'minimal (the model took the setting)' if thought is not None else 'not set'}")
            return cm, session
        raise LiveUnavailable(f"no Live model worked: {str(last)[:200]}")

    async def _converse(self, mic, prefix, say):
        loop = asyncio.get_running_loop()
        convo = _Convo(self.clock)
        types = self._types()
        self.unanswered, self.dropped = [], False
        recap = self._chat_so_far()
        if self.camera_factory is not None and camera.status()["on"]:
            recap += "\n" + camsight.NOTE
        cm, session = await self._open(lambda lang: live_config(types, self.tool_list, convo.handle, recap, language=lang), say)
        self.carry_on = None
        convo.cm, convo.session = cm, session
        self.spoken_now = lambda: self.his_words(convo)
        say(f"[live] model: {self.model}")
        player = self._player_factory() if self._player_factory else Player()
        self._player = player
        self._line_lock = asyncio.Lock()
        warm = None
        if self.one_voice:
            connector = self._connector()
            self._reader = reader.LineReader(lambda: connector(model=self.model, config=reader_config(types)), _sound, self.clock,
                                             start_within=RELAY_WAIT)
            self._running = (loop, convo, say)

            async def warm_up():
                try:
                    await self._reader.open()  # ready before the first line, so it starts at once
                    if not self.ack_clip and config.LIVE_ACK_TEXT:
                        async with self._line_lock:
                            self.ack_clip = ack.load(self.model) or await ack.record(self._reader, self.model, say)
                except Exception as err:
                    say(f"(live: the line reader could not connect yet: {describe(err)})")
            warm = asyncio.create_task(warm_up())
        outq = asyncio.Queue()

        def muted():
            # Only a yes/no question (answered through the local recorder) and the local voice mute the line.
            return (convo.tool_running and confirm.is_asking()) or self._local_busy > 0

        def talking():
            return player.busy() or self.clock() - self._last_audio_end < config.SPEAK_COOLDOWN

        verifier = speakerid.current()
        gate = speakerid.StreamGate(verifier, self.clock, say=say) if verifier is not None else None  # speaker lock: see StreamGate
        convo.locked = gate is not None
        if self._source_factory:
            source = self._source_factory(mic, lambda: muted() or talking())
        else:
            # WHY: without your voiceprint any voice could stop him (a video did, 14 times on 27 December), so the mic is shut
            # while he talks. With headphones you can ask for it: TALK_OVER=mine (a voice as loud as yours) or =1 (any voice)
            asked = (config.TALK_OVER or config.TALK_OVER_MINE) and echomod.headphones()
            echo = self._echo(say) if gate is not None or asked else None
            if echo is not None and gate is None:
                echo.own_only = config.TALK_OVER_MINE
            convo.headphones = getattr(echo, "headphones", False)
            player.on_sound = echo.played if echo is not None else None
            source = MicSource(mic, muted, talking=talking, echo=echo)

        vad = self.vad_factory() if self.vad_factory else None

        def to_gemini(chunk, raw=None):  # runs on the mic thread; the gate holds a voice back until it has been checked
            self._recent.append(chunk)
            level = np.abs(np.frombuffer(chunk, dtype=np.int16)).mean() / 32768.0 if len(chunk) >= 2 else 0.0
            convo.loudest = 0.0 if player.busy() else max(convo.loudest, float(level))
            convo.over = player.busy() or self._reading  # while he talks, only blocks with your voice in them come here
            now = self.clock()
            if now - convo.mic_last_at > 0.5:  # no blocks arrive while the mic is shut
                convo.mic_open_at = now
            convo.mic_last_at, convo.boost = now, getattr(getattr(source, "auto_gain", None), "gain", 1.0)
            if level > config.LIVE_VOICE_LEVEL:
                convo.last_voice_at = self.clock()  # WHY: restart the silence countdown now, not when the transcript arrives
            raw = chunk if raw is None else raw
            talk = getattr(source, "echo", None)
            if convo.headphones and gate is None and getattr(talk, "cut_now", False) and player.busy():
                talk.cut_now = False  # once per sentence
                loop.call_soon_threadsafe(self._cut_by_voice, convo, player, say)
            for out, plain in (gate.feed(chunk, raw) if gate else [(chunk, raw)]):
                loop.call_soon_threadsafe(outq.put_nowait, plain)  # WHY not the lifted sound: the lift is for the wake word
                if vad is not None:
                    # WHY: with the speaker lock on, only speech it confirmed as yours may count as "you spoke". Quiet
                    # parts of a video slip under the lock's level, and they made the 5 s silent-line check reconnect.
                    heard = out if gate is None or gate.yours else bytes(len(out))
                    self._watch_speech(convo, vad, heard)

        def picture(jpeg):  # runs on the sight thread: one screen picture, in memory only
            if not convo.reconnect:
                loop.call_soon_threadsafe(outq.put_nowait, ("video", jpeg))

        def camera_line(line):  # the watcher's thread: the webcam was taken away
            if self.announce(line) is None:
                self.say_local(line)

        cam_obj = self.camera_factory(picture, camera_line) if self.camera_factory is not None else None
        convo.camera = cam_obj

        def pc_active():
            if cam_obj is not None and cam_obj.watching and not cam_obj.by_itself:
                return False  # one video stream at a time: you asked him to watch, so the camera has it
            if stopflag.is_stopped():
                return False  # "stop" means he stops looking too
            return convo.pc_running or self.clock() - convo.pc_last_end < config.SIGHT_TAIL

        for frame in prefix:  # words said in the same breath as "hey jarvis"
            for out in (gate.feed(self._pcm(frame)) if gate else [self._pcm(frame)]):
                outq.put_nowait(out)
        def on_stop(reason):  # any thread: voice watcher, pynput listeners
            if self._is_answer(reason):
                say("[live] a yes/no is open: his name is part of your answer, not a stop")
                return  # WHY: "Jarvis, ... yes" at 11:44:09 on 25 December stopped him instead of answering
            if self._is_call(reason, convo, player):
                convo.called = True
                say("[live] hey Jarvis: he is listening")
                return
            stopflag.request_stop(reason, self.clock())
            say(f"[live] stop requested ({reason})")

        watchers = []
        if config.LIVE_INTERRUPT:
            if self.interrupt_factory is not None:
                watchers.append(self.interrupt_factory(mic, on_stop))
            if self.input_watcher_factory is not None:
                watchers.append(self.input_watcher_factory(on_stop))
        sight_obj = self.sight_factory(picture, pc_active) if (self.sight_factory is not None and config.SIGHT) else None
        convo.sight = sight_obj
        if sight_obj is not None:
            watchers.append(sight_obj)
        if cam_obj is not None:
            watchers.append(cam_obj)
        for w in watchers:
            w.start()
        if cam_obj is not None:
            cam_obj.screen_busy = pc_active
            if camera.status()["on"]:  # in its own thread: turning on can take a moment
                threading.Thread(target=cam_obj.start_by_itself, daemon=True, name="camera-from-the-start").start()
        for frame in self._said_meanwhile():  # what you said while the line was opening
            for out in (gate.feed(self._pcm(frame)) if gate else [self._pcm(frame)]):
                outq.put_nowait(out)
        convo.source = source
        source.start(to_gemini)
        status.publish("listening")
        sender = asyncio.create_task(self._send(types, outq, convo))
        receiver = asyncio.create_task(self._receive(types, player, convo, say))
        link = None
        self.lost_internet = False
        net = asyncio.create_task(self._watch_internet(convo, say)) if self.net_check is not None else None
        try:
            while not convo.done:
                await asyncio.sleep(0.05)
                now = self.clock()
                if self._spoken_text and now < self._spoken_until and player.busy():
                    self._spoken_until = now + 3.0
                if sender.done() and sender.exception():
                    convo.error = sender.exception()
                    break
                if link is None and receiver.done() and receiver.exception():
                    convo.error = receiver.exception()
                    break
                if convo.called:
                    convo.called = False
                    convo.turn_done, convo.quiet_since, convo.deadline, convo.last_voice_at = True, None, None, now
                    status.publish("listening")
                self._confirm_due(convo, now, say)
                silent = self._unheard(convo, player, now)
                if silent and not convo.lost and link is None and self._still_silent(convo, now, say):
                    say(f"(live: you spoke and nothing from Google for {self.unheard_seconds:g} s: reconnecting)")
                    geminilog.record("live", "silent line: speech heard, no message from Google")
                    convo.lost, convo.silent_messages = "silent line", convo.messages
                    convo.silent_reconnects += 1
                    convo.phrase_at = convo.phrase_ended = None
                    convo.phrase_ok = False
                if convo.lost and link is None:
                    receiver.cancel()
                    link = asyncio.create_task(self._reconnect(convo, types, say))
                if link is not None:
                    self._handle_stop(convo, player, say)
                    if not link.done():
                        continue
                    if link.exception():
                        convo.error = link.exception()
                        break
                    link, convo.lost = None, None
                    receiver = asyncio.create_task(self._receive(types, player, convo, say))
                    continue
                convo.gate.due(now)
                self._start_early(convo, now, say)
                self._hold_due(convo, player, now, say)
                self._heard_you(convo, player, now)
                self._flush_waiting(convo, player, say)
                if convo.pc_hold and not self._maybe_pc(convo):
                    self._release(player, convo, say)
                await self._promise_overdue(convo, player, now, say)
                await self._relay_due(types, convo, player, now, say)
                self._countdown(convo, player, now)
                self._captions_due(convo, now)
                req = convo.request
                slow = "get_time" in convo.acting or (req is not None and (convo.screen_seen or (req.problem() or req.figures or req.apart)))  # checked whole
                whole = not slow or (_WHOLE.search(convo.held_text) and now - convo.held_at >= HOLD_MAX)
                if convo.held_since is not None and now - convo.held_since >= (HOLD_MAX if whole else HOLD_FAILED):
                    self._release(player, convo, say)
                    convo.turn_done = True  # Google may never close this turn: without this the line would stay open
                if convo.plain_due is not None and now >= convo.plain_due and not player.busy() and not convo.tools_active:
                    convo.plain_due = None
                    self._have_said(convo, claims_check.NOT_DONE)
                if convo.answer_due is not None and now >= convo.answer_due:
                    self._say_outcome(player, convo, say)
                if self._no_answer_yet(convo, player, now):
                    convo.owed_since = None
                    convo.claimed = True  # this line is the answer: a late one from Google is not a second
                    self._have_said(convo, NO_ANSWER)
                self._local_due(convo, player, now, say)
                waiting_for_google = convo.phrase_at is not None and self._may_reconnect_silent(convo)
                if (convo.deadline is not None and now > convo.deadline and not player.busy() and not convo.tool_running
                        and not waiting_for_google and not self._owes_answer(convo) and not convo.lines
                        and not convo.waiting
                        and not convo.confirming
                        and not self._still_speaking(convo, now)):
                    say(self._speech_before_close(convo, now))
                    convo.why_closed = (f"you said goodbye: {convo.last_words[:120]!r}" if convo.ending
                                        else f"silence after {convo.last_words[:120]!r}")
                    break
                self._handle_stop(convo, player, say)
                age = now - convo.start
                task_running = convo.tool_running or now - convo.last_tool_end < config.LIVE_TASK_GRACE
                # WHY: LIVE_MAX_SECONDS is for a chat that drags on, it must not cut a PC task in half
                # only silence, "off" or the hard limit end a watch you asked for
                watching = convo.camera is not None and convo.camera.watching and not convo.camera.by_itself
                if (age > config.LIVE_MAX_SECONDS and not task_running and not watching and not player.busy() and not self._still_speaking(convo, now)) or age > config.LIVE_HARD_SECONDS:
                    convo.why_closed = "time limit"
                    break
        finally:
            if net is not None:
                net.cancel()
            if convo.error is not None and self._owed(convo):
                self.unanswered = self._spoken_part()
            self._release(player, convo, say)
            trace.finish(convo.request, "live")
            if convo.job is not None and not stopflag.is_stopped() and not convo.job.replaced:
                convo.job.detached = True
                say("[live] the line is closing; the job carries on and I will say the result")
            if convo.request is not None:
                convo.request.stop()  # the conversation is over: nothing may ask or act for it any more
            for w in watchers:
                w.stop()
            source.stop()
            self._running = None  # from here a new line is spoken by whoever asked for it
            self._half_done = bool(convo.tools_active or convo.turn_actions)
            tasks = [sender, receiver, *convo.tool_tasks, *convo.checks] + ([link] if link else []) + ([warm] if warm else [])
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            convo.checked_len = len(convo.user_text)  # closing: nothing left to listen back to
            self._finish_turn(convo, say)
            why = convo.why_closed or (f"error: {describe(convo.error)}" if convo.error is not None else "stopped")
            say(f"[live] conversation over ({why})")
            conversation.log(convo.last_words, f"closed: {why.partition(':')[0]}")
            stages.write(convo.stage)
            convo.stage = None
            turnlog.write(self._turn, say, self.clock())
            self._turn = None
            deadline = self.clock() + 120
            while player.busy() and not stopflag.is_stopped() and self.clock() < deadline:  # let the last words finish
                await asyncio.sleep(0.05)
            if convo.truth and convo.error is None and not stopflag.is_stopped():
                line, convo.truth, convo.owed_since = convo.truth, None, None
                await asyncio.to_thread(self.say_local, line)
            if self._reader is not None:
                await self._reader.close()
                self._reader, self._reading = None, False
            if hasattr(player, "close"):
                player.close()
            try:
                await convo.cm.__aexit__(None, None, None)
            except Exception:
                pass
            status.publish("idle")
        if convo.error is not None:
            if not convo.got_anything:
                raise LiveUnavailable(describe(convo.error))
            say(f"(live: the connection broke: {describe(convo.error)})")
            self.dropped = True
            if not self.lost_internet:  # with no internet the next check says when it is back
                self.mark_down()
            page = web_lookup.in_request(convo.request) if convo.request is not None and not convo.request.spoken else None
            if page is not None:  # the page was read: answer from it here instead of giving up
                line = await asyncio.to_thread(web_lookup.local_answer, convo.request.words, page)
                say(f"Jarvis: {line}")
                await asyncio.to_thread(self.say_local, line)
            elif self._half_done:  # everything else LiveVoiceLoop carries on with
                await asyncio.to_thread(self.say_local, BROKE)  # never stop half way in silence
        return convo.exchanges

    # --- "hey jarvis" in an open line ---
    @staticmethod
    def _is_answer(reason):
        """True when a yes/no is open and what was heard is your answer to it: only a clear "stop" or "cancel" stops him."""
        return bool(confirm.is_asking() and reason.startswith("voice")
                    and not re.search(r"\b(?:stop|cancel)\b", reason.partition(": ")[2], re.I))

    def _is_call(self, reason, convo, player):
        """True when "hey jarvis" is you calling him, not stopping him: he is neither speaking nor working."""
        if not reason.startswith("voice") or stopflag.is_stop_phrase(reason.partition(": ")[2].strip("'\"")):
            return False
        if player.busy() or self._local_busy > 0 or convo.tools_active > 0:
            return False
        if convo.answer.started is not None and not convo.answer.complete and not convo.drop_audio:
            return False
        asked = (not convo.turn_done and stopflag.is_new_instruction(convo.user_text)
                 and self.clock() - (convo.last_user_text_at or float("-inf")) < 5.0)
        return not asked  # words he is still working out an answer to

    # --- while you are still talking ---
    def _start_early(self, convo, now, say):
        """Google hands over your words when you have finished. This PC listens to the first part of a long sentence itself, and
        opens the app it names. Only that: opening is harmless, and everything else waits for the whole sentence."""
        if self.ahead is None or not convo.locked or now - convo.spoke_at > 0.5:
            convo.talking_since = None
            return
        if convo.talking_since is None:
            convo.talking_since, convo.ahead_done = now, set()
        if (now - convo.talking_since < AHEAD_AFTER or now - convo.ahead_at < AHEAD_EVERY or convo.ahead_busy or convo.ahead_done
                or convo.tools_active or confirm.is_asking() or stopflag.is_stopped()):
            return
        convo.ahead_at, convo.ahead_busy = now, True
        hear, app_in = self.ahead
        audio = np.frombuffer(b"".join(list(self._recent)), dtype=np.int16).astype(np.float32) / 32768.0

        def work():
            try:
                app = app_in(hear(audio))
                if app and app not in convo.ahead_done:
                    convo.ahead_done.add(app)
                    say(f"[live] you are still talking: opening {app} already")
                    self._run_tool("open_app", {"app_name": app}, Request(f"open {app}"))
            except Exception as err:
                say(f"(live: could not start early: {err})")
            finally:
                convo.ahead_busy = False
        threading.Thread(target=work, daemon=True, name="start-early").start()

    # --- a line that has gone silent ---
    def _watch_speech(self, convo, vad, pcm):
        """Mic thread: note clear speech (the local voice detector) that Google has not reacted to yet."""
        x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        for i in range(0, len(x) - 511, 512):
            if float(vad.process(x[i:i + 512])) >= CLEAR_SPEECH_PROB:
                convo.spoke_at = self.clock()
                convo.phrase_ended = None  # you talked on after a pause: the 5 s of silence start when you really stop
                if convo.phrase_voiced == 0.0:
                    convo.phrase_messages = convo.messages
                convo.phrase_voiced += 512 / SEND_RATE
                convo.phrase_quiet = 0.0
                if convo.phrase_voiced >= CLEAR_SPEECH_SECONDS and convo.phrase_at is None and convo.messages == convo.phrase_messages:
                    convo.phrase_at = self.clock()
            else:
                convo.phrase_quiet += 512 / SEND_RATE
                if convo.phrase_quiet >= PHRASE_END_SECONDS:
                    if convo.phrase_at is not None and convo.phrase_ended is None:
                        convo.phrase_ended = self.clock()
                    convo.phrase_voiced = 0.0

    def _may_reconnect_silent(self, convo):
        """At most twice a conversation, and never twice with nothing from Google in between: TV noise cannot loop."""
        return convo.silent_reconnects < SILENT_RECONNECTS and convo.messages != convo.silent_messages

    def _unheard(self, convo, player, now):
        if convo.phrase_at is None:
            return False
        if convo.messages != convo.phrase_messages or convo.tools_active > 0 or player.busy():
            convo.phrase_at = convo.phrase_ended = None
            return False
        ended = convo.phrase_ended
        return ended is not None and now - ended >= self.unheard_seconds and self._may_reconnect_silent(convo)

    def _still_speaking(self, convo, now):
        """You were heard a moment ago, so the line stays open, however long you talk. Without your voiceprint it could be a TV,
        and that can only hold it for SPEAKING_HOLD_MAX."""
        if convo.locked and now - convo.spoke_at < SPEAKING_GRACE:
            return True
        if now - max(convo.last_voice_at, convo.spoke_at) >= SPEAKING_GRACE:
            convo.held_for_speech = None
            return False
        if convo.held_for_speech is None:
            convo.held_for_speech = now
        return now - convo.held_for_speech < SPEAKING_HOLD_MAX

    def _speech_before_close(self, convo, now):
        last = max(convo.last_voice_at, convo.spoke_at)
        heard = "no speech heard on this line" if last == float("-inf") else f"speech last heard {now - last:.1f} s before"
        # WHY the level: it tells apart "you were not talking" from "the mic was too low to count"
        mic = (f", mic open {now - getattr(convo, 'mic_open_at', now):.1f} s, loudest {getattr(convo, 'loudest', 0.0):.4f} "
               f"(speech counts from {config.LIVE_VOICE_LEVEL}), mic boost {getattr(convo, 'boost', 1.0):.1f}x for this PC's own ears only "
               "(speech check, local Whisper); Google got your mic unboosted")
        return f"[live] closing on silence: {heard}{mic}"

    def _countdown(self, convo, player, now):
        """The follow-up countdown starts when the voice has REALLY stopped (not at turn_complete, which comes while a long answer
        is still playing) and restarts whenever you are heard speaking."""
        if convo.judging:  # the line must not close before the question is answered
            convo.deadline = None
            return
        if convo.ending:  # after the goodbye: a short wait, then back to the wake word
            # WHY: the closing time starts only when everything you are owed has been said and has finished playing
            if (player.busy() or now - self._last_audio_end < config.SPEAK_COOLDOWN or (not convo.turn_done and now - convo.ending_at < 10)
                    or convo.tools_active or convo.outbox or self._owes_answer(convo)):
                convo.quiet_since, convo.deadline = None, None
                return
            if convo.quiet_since is None:
                convo.quiet_since = now
            convo.deadline = min(max(convo.quiet_since, convo.last_voice_at), convo.quiet_since + 15) + config.END_LINGER_SECONDS
            return
        window = self._window(convo)
        ears = self.transcribe is not None
        if ears:
            busy = bool(player.busy())
            if not busy:
                convo.playing_real = None
            elif convo.playing_real is None:
                convo.playing_real = convo.real  # decided by the words this answer is to
            if convo.tool_running or (busy and convo.playing_real):
                convo.window_from = now
            expired = now - convo.window_from > window
            # WHY without turn_done: talk in the background may never be answered, and must not hold the line open
            if expired and convo.real is not True and not busy and not convo.tool_running and not convo.confirming:
                convo.deadline = now
                return
        if not convo.turn_done or convo.tool_running:
            return
        if player.busy() or now - self._last_audio_end < config.SPEAK_COOLDOWN:
            convo.quiet_since = None
            convo.deadline = None
            return
        if convo.quiet_since is None:
            convo.quiet_since = now
        convo.deadline = (convo.window_from if ears else max(convo.quiet_since, convo.last_voice_at)) + window

    def _window(self, convo):
        """How long the line stays open in silence: your own setting, or longer when you asked him to wait."""
        watching = convo.camera is not None and convo.camera.watching and not convo.camera.by_itself
        return max(convo.window or 0.0, idle_seconds(), config.CAMERA_SIGHT_SILENCE if watching else 0.0)

    # --- is it really you? ---
    def _confirm_due(self, convo, now, say, ending=False):
        """Have this PC's own ears listen to what Google wrote down. Only words they hear keep the line open."""
        if (self.transcribe is None or convo.confirming or convo.turn_confirmed
                or len(convo.user_text) <= convo.checked_len):
            return
        still = now - (convo.last_user_text_at or now)
        if not ending and still < CHECK_AFTER and now - (convo.unchecked_since or now) < CHECK_ANYWAY:
            return
        convo.checked_len, convo.unchecked_since = len(convo.user_text), None
        audio = b"".join(list(self._recent))
        if not audio:
            return
        convo.confirming = True
        turn = convo.turn_no

        async def run():
            try:
                mine = await asyncio.to_thread(self._hear, audio)
            except Exception as err:
                say(f"(live: the second hearing failed: {err})")
                mine = None  # could not listen: not held against you
            finally:
                convo.confirming = False
            self._heard_as(convo, mine, self.clock(), turn)

        task = asyncio.get_running_loop().create_task(run())
        convo.checks.add(task)
        task.add_done_callback(convo.checks.discard)

    def _heard_as(self, convo, mine, now, turn=None):
        current = turn is None or turn == convo.turn_no  # an answer about an earlier turn says nothing about this one
        if mine == "":
            if current and not convo.turn_confirmed:
                convo.real = False
        else:
            convo.window_from = now
            if current:
                convo.real = convo.turn_confirmed = True

    def _still_silent(self, convo, now, say):
        """True when the line may be called silent: this PC also heard words in what Google never answered."""
        if self.transcribe is None or convo.phrase_ok:
            return True
        if convo.confirming:
            return False
        keep = int((now - convo.phrase_at + 1.5) * SEND_RATE) * 2
        audio = b"".join(list(self._recent))[-keep:]
        convo.confirming = True

        async def run():
            try:
                mine = await asyncio.to_thread(self._hear, audio)
            except Exception as err:
                say(f"(live: the second hearing failed: {err})")
                mine = None
            finally:
                convo.confirming = False
            if mine == "":
                say("(live: nothing from Google, and this PC heard no words either: not reconnecting)")
                convo.phrase_at = convo.phrase_ended = None
            else:
                convo.phrase_ok = True
                self._heard_as(convo, mine, self.clock())

        task = asyncio.get_running_loop().create_task(run())
        convo.checks.add(task)
        task.add_done_callback(convo.checks.discard)
        return False

    def _utterance(self, convo):
        return convo.user_text[max(convo.local_from, convo.text_at_stop):].strip()

    def _try_resume(self, convo, player, say):
        """"continue" / "I'm waiting" after you stopped him: say it again from the start of the cut sentence, in his own voice."""
        if self._cut is None or convo.local_handled or not _RESUME.match(self._utterance(convo)):
            return False
        answer, heard, when = self._cut
        self._cut = None
        if self.clock() - when > RESUME_WITHIN or not answer.audio:
            return False
        audio, text = sentence_restart(bytes(answer.audio), answer.text, heard)
        stopflag.clear()
        convo.local_handled, convo.drop_audio, convo.local_answer = True, True, text
        convo.local_from, convo.local_due, convo.caption_queue = len(convo.user_text), None, []
        convo.keep_local = 0 if answer.complete else 1
        player.clear()
        for i in range(0, len(audio), RECV_RATE // 5):  # 100 ms pieces, so a stop can still empty the queue
            player.write(audio[i:i + RECV_RATE // 5])
        again = _Answer()
        again.audio, again.text, again.started, again.complete = bytearray(audio), text, self.clock(), True
        again.ends = again.started + len(audio) / (2.0 * RECV_RATE)
        self._last_answer, convo.play_end, self._last_audio_end = again, again.ends, self.clock()
        self._spoken_text, self._spoken_until = text, again.ends + 3.0
        if self.captions is not None:
            self.captions.live_reply(text, again.ends - again.started)
        status.publish("speaking")
        say("[live] saying the cut sentence again")
        return True

    def _local_ready(self, convo, now):
        """Have your words settled? Not while you are still making sound; sooner when the mic has clearly gone quiet."""
        quiet, still = now - convo.last_voice_at, now - (convo.last_user_text_at or now)
        if quiet < STILL_TALKING and still < 1.5:
            return False
        if now >= convo.local_due:
            return True
        heard = convo.last_voice_at > float("-inf")
        return self.local_matcher is not None and heard and quiet >= QUIET_EARLY and still >= TEXT_EARLY

    def _maybe_pc(self, convo):
        """Might this PC be about to answer these words itself? Then not one sound of Gemini's is played yet."""
        if convo.local_handled or convo.request is not None or convo.relay is not None or self.local_matcher is None:
            return False
        text = self._utterance(convo)
        if not text:
            return convo.answer.started is None  # his sound came before your words did
        if convo.local_due is None:
            return False
        return bool(self.local_matcher(text))

    def _local_due(self, convo, player, now, say):
        """Your words have settled: a command the PC knows is done here (no model) and Gemini's own tool call and answer for
        these words are dropped, so nothing runs or is said twice. Words that do not fully match stay with Gemini, and so does
        everything once Gemini has already run a tool for them."""
        if convo.local_due is None or convo.local_handled or stopflag.is_stopped() or not self._local_ready(convo, now):
            return
        if self._names_pending(convo, say):
            return  # "open Java" may be "open Jarvis": this PC listens first (local_due stays)
        convo.local_due = None
        text = self._utterance(convo)
        if not text or convo.request is not None or convo.tools_active:
            return
        if self._try_resume(convo, player, say):
            return
        if self.local_matcher is None:
            if self.local_handler is None or (convo.answer.started is not None and not convo.drop_audio):
                return  # without a way to look first, an answer that has started is never taken over
        elif not self.local_matcher(text):
            return
        self._take(convo, player, text, say, self.local_handler)

    def _names_pending(self, convo, say):
        """True while this PC is still listening to words that name an app. Its names then replace Google's (jarvis/heardnames.py)."""
        if convo.naming:
            return True
        text = self._utterance(convo)
        if self.transcribe is None or convo.named == text or not heardnames.opens(text) or not self._recent:
            return False
        audio, turn = b"".join(list(self._recent)), convo.turn_no

        def apply(mine):
            if turn != convo.turn_no:
                return
            start = max(convo.local_from, convo.text_at_stop)
            said = convo.user_text[start:]
            fixed = heardnames.correct(said, mine)
            if fixed != said:
                say(f"(live: Google heard {said.strip()!r}, this PC heard {(mine or '').strip()!r}: going with {fixed.strip()!r})")
                convo.user_text = convo.user_text[:start] + fixed
                if convo.request is not None:
                    convo.request.words = convo.user_text.strip()
            convo.named = self._utterance(convo)

        def listen():
            try:
                return self._hear(audio)
            except Exception as err:
                say(f"(live: the second hearing failed: {err})")
                return None
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            apply(listen())
            return False
        convo.naming = True

        async def run():
            try:
                apply(await asyncio.to_thread(listen))
            finally:
                convo.naming = False
        task = loop.create_task(run())
        convo.checks.add(task)
        task.add_done_callback(convo.checks.discard)
        return True

    def _hear(self, audio):
        if self.transcribe is None or not audio:
            return None
        return self.transcribe(np.frombuffer(audio, dtype=np.int16).astype(np.float32) / 32768.0)

    def _take(self, convo, player, text, say, handler):
        """This PC answers: Gemini's sound and tool calls for these words are dropped before they are heard."""
        spoke_at = convo.last_user_text_at or self.clock()
        before = convo.drop_audio
        convo.claimed = convo.local_handled = convo.drop_audio = True
        convo.local_turn = convo.turn_no
        convo.claimed_at = self.clock()
        convo.local_from = len(convo.user_text)
        convo.held, convo.held_text, convo.held_since, convo.caption_queue = [], "", None, []
        convo.pc_hold = False
        convo.promise_due, convo.nudged, convo.owed_since, convo.asked_himself = None, False, None, False
        convo.owed = None
        if self.local_matcher is not None and convo.answer.started is not None:
            player.clear()  # his "On it." stops here: the PC's answer is the only one
            convo.play_end = convo.last_chunk_start = float("-inf")
        if convo.stage is None:
            convo.stage = stages.new(spoke_at)
        convo.stage.update(route="local", call=self.clock(), done=None, spoken=None, tool="")
        try:
            loop = asyncio.get_running_loop() if self.local_matcher is not None else None
        except RuntimeError:
            loop = None
        if loop is None:
            line = self._local_done(convo, player, text, self._call_local(text, say, handler), spoke_at, before, say)
            if line:
                self.say_local(line)
            return
        # WHY a task: a command may ask you yes or no or wait for a window; the line must keep being read meanwhile
        convo.local_running = convo.tool_running = True
        convo.tools_active += 1
        convo.deadline = None
        task = loop.create_task(self._local_task(convo, player, text, spoke_at, before, say, handler))
        convo.tool_tasks.add(task)
        task.add_done_callback(lambda t, c=convo: self._tool_task_done(t, c))

    async def _local_task(self, convo, player, text, spoke_at, before, say, handler=None):
        try:
            answer = await asyncio.to_thread(self._call_local, text, say, handler)
            line = self._local_done(convo, player, text, answer, spoke_at, before, say)
        finally:
            convo.tools_active -= 1
            convo.tool_running = convo.tools_active > 0
            convo.local_running = False
            convo.last_tool_end = self._last_audio_end = self.clock()
        if line and not stopflag.is_stopped():
            await asyncio.to_thread(self.say_local, line)
        if convo.claimed:
            convo.turn_done, convo.quiet_since, convo.deadline = True, None, None  # the follow-up countdown starts now

    def _call_local(self, text, say, handler=None):
        """Run the command as one request of its own, so that a yes/no it asks can be asked and answered."""
        req = Request(text)
        req.turn_open = True
        intent.set_user_text(text)
        confirm.set_second_opinion(self._local_hearing)
        confirm.new_request_reset()
        stopflag.begin_task()
        try:
            with req.tool():
                return (handler or self.local_handler)(text)
        except Exception as err:
            say(f"(live: local command failed: {err})")
            # not handed to Gemini: it may have half happened, and it must not be done twice
            return res.failed(f"local command failed: {err}", "error", say="That did not work, so please check.")
        finally:
            intent.set_user_text(None)
            confirm.set_second_opinion(None)

    def _local_done(self, convo, player, text, answer, spoke_at, before, say):
        """Record what the PC did. Returns the sentence the local voice should say now, or None."""
        if answer is not None and self._turn is not None:
            self._turn["route"] = "local"
        if answer is None:  # not ours after all (nothing was done): Gemini has these words again
            convo.claimed = convo.local_handled = False
            convo.drop_audio = before
            convo.local_from = 0
            if convo.stage is not None:
                convo.stage.update(route="gemini", call=None)
            return None
        if convo.stage is not None:
            convo.stage["done"] = self.clock()
        return self._local_finish(convo, text, answer, self.clock() - spoke_at, "command", say)

    def _local_finish(self, convo, text, answer, took, kind, say):
        bad = isinstance(answer, res.Result) and failed(answer)
        answer = checkpoint.local(answer) if answer else ""
        convo.local_answer = answer
        self.local_log.append(took)
        request.log_call("local command", {}, (answer or "no answer")[:160], bad or not answer)
        trace.write(None, text, answer, "live local command")
        say(f"[live] {kind} done locally {took:.2f}s after the last transcribed word ({text[:40]!r}; target under 1 s for commands)")
        try:
            Path(config.DATA_DIR).mkdir(parents=True, exist_ok=True)
            with open(Path(config.DATA_DIR) / "live-local.csv", "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')},{kind},{took:.3f}\n")
        except Exception:
            pass
        if not answer:
            return None
        if self.one_voice and self._reader is not None and self._running is not None:
            self._note_local(convo, text, answer, say)  # the words show at once, his voice reads them
            self._queue_line(convo, answer, say)
            return None
        if self.local_speak is None or self.local_matcher is None or config.LOCAL_ANSWER_VOICE == "gemini":
            self._have_said(convo, answer, recorded=True)
            return None
        self._note_local(convo, text, answer, say)
        return answer

    def _note_local(self, convo, text, answer, say):
        if convo.user_text.strip():
            convo.model_text = answer
        else:  # Google had already closed the turn: save the exchange here
            say(f"Jarvis: {answer}")
            memory.save_message("user", text, False)
            memory.save_message("model", answer, False)
            self._history.append((text, answer))
            convo.local_answer = ""  # WHY: left behind, it was printed as the answer to the next ignored talk
        self._spoken_text, self._spoken_until = answer, self.clock() + 6.0
        if self.captions is not None:
            self._show(answer)
        if convo.stage is not None:
            convo.stage["spoken"] = self.clock()

    async def _local_first(self, convo, player, calls, say):
        """Gemini wants a tool. True when the PC does these words itself (the call is then dropped). Words that do not match
        go straight through; only a full match waits, until your words have settled."""
        began = time.monotonic()
        while True:
            if convo.claimed or convo.local_handled:
                while convo.local_running:
                    await asyncio.sleep(0.02)
                if convo.claimed or convo.local_handled:
                    return True
                return False
            if self.local_handler is None or self.local_matcher is None or convo.request is not None or stopflag.is_stopped():
                return False
            text = self._utterance(convo)
            waited = time.monotonic() - began
            if not text:
                return False
            elif convo.local_due is None or not (convo.naming or heardnames.opens(text) and convo.named != text or self.local_matcher(text)):
                return False
            elif self._local_ready(convo, self.clock()):
                self._local_due(convo, player, self.clock(), say)
                if not convo.claimed and not convo.naming:
                    return False
                if convo.claimed:
                    continue
            if waited > config.LIVE_LOCAL_SETTLE + 1.5:
                return False
            await asyncio.sleep(0.03)

    def _captions_due(self, convo, now):
        """Hand the subtitle bar the words whose time has come (the newest due text replaces the older ones)."""
        if self.captions is None or not convo.caption_queue:
            return
        due = [item for item in convo.caption_queue if item[0] <= now]
        if not due:
            return
        convo.caption_queue = [item for item in convo.caption_queue if item[0] > now]
        remaining = max(0.0, convo.play_end - now)
        self.captions.live_reply(due[-1][1], remaining)

    def _handle_stop(self, convo, player, say):
        """A stop was requested since we last looked: silence now and drop the rest of the old answer."""
        at = stopflag.stopped_at()
        if not stopflag.is_stopped() or at <= convo.handled_stop:
            return
        convo.handled_stop = at
        self._keep_cut(convo, at)
        player.clear()
        convo.drop_audio = True
        convo.waiting = []
        convo.gate.clear()
        self._end_request(convo)
        convo.caption_queue = []
        convo.play_end = convo.last_chunk_start = float("-inf")
        if self.captions is not None:
            self.captions.clear()  # the words on the bar go with the voice
        convo.text_at_stop = len(convo.user_text)
        self._last_audio_end = 0.0  # no echo is coming any more: the mic (and your next instruction) goes through at once
        status.publish("listening")
        took = self.clock() - at
        self.stop_reactions.append(took)
        say(f"[live] stopped: audio cleared {took:.2f}s after the request")

    def _clear_stop_if_new_instruction(self, convo):
        """You said something new after the stop: lift the stop so the new task can run."""
        if stopflag.is_stopped() and stopflag.is_new_instruction(convo.user_text[convo.text_at_stop:]):
            stopflag.clear()
            convo.drop_audio = False

    def _said_meanwhile(self) -> list:
        """The microphone since "hey Jarvis", in 128 ms pieces (at most the last 8 s), and stops keeping it."""
        tail, self.tail = self.tail, None
        if tail is None:
            return []
        frames = [tail.pending] if len(tail.pending) else []
        while not tail.q.empty():
            frames.append(tail.q.get_nowait())
        tail.__exit__(None, None, None)
        frames = frames[-250:]
        return [np.concatenate(frames[i:i + 4]) for i in range(0, len(frames), 4)]

    def _pcm(self, frame):
        arr = np.asarray(frame)
        if arr.dtype != np.int16:
            arr = np.clip(arr * 32768.0, -32768, 32767).astype(np.int16)
        return arr.tobytes()

    async def _send(self, types, outq, convo):
        while True:
            chunk = await outq.get()
            if isinstance(chunk, bytes):
                self._sent.append(chunk)
            if convo.reconnect:
                continue  # kept in _sent: the new line gets it
            try:
                again, convo.again = convo.again, []
                for piece in again:
                    if isinstance(piece, str):
                        await convo.session.send_realtime_input(text=piece)
                    else:
                        await convo.session.send_realtime_input(audio=types.Blob(data=piece, mime_type=f"audio/pcm;rate={SEND_RATE}"))
                if isinstance(chunk, tuple):  # ("video", jpeg bytes): one picture of the screen
                    await convo.session.send_realtime_input(video=types.Blob(data=chunk[1], mime_type="image/jpeg"))
                else:
                    await convo.session.send_realtime_input(audio=types.Blob(data=chunk, mime_type=f"audio/pcm;rate={SEND_RATE}"))
            except Exception as err:
                if not convo.reconnect and not convo.lost:
                    convo.lost = self._dropped(convo, err)  # raises when there is nothing to carry on

    async def _receive(self, types, player, convo, say):
        # session.receive() ends after each finished answer, so it is called again for the next one
        while True:
            try:
                async for msg in convo.session.receive():
                    convo.messages += 1
                    content = getattr(msg, "server_content", None)
                    if content is not None:
                        await self._on_content(content, player, convo, say)
                    call = getattr(msg, "tool_call", None)
                    if call is not None and call.function_calls:
                        # WHY a separate task: awaiting it here froze this loop, so nothing you said (transcripts, "stop",
                        # Gemini's cancellation) was read until the tool ended.
                        task = asyncio.create_task(self._on_tool_call(convo.session, types, call, convo))
                        convo.tool_tasks.add(task)
                        task.add_done_callback(lambda t, c=convo: self._tool_task_done(t, c))
                    if getattr(msg, "tool_call_cancellation", None) is not None:
                        stopflag.supersede("Gemini cancelled the tool call")  # you spoke over it: the running task gives up at its next action
                        self._end_request(convo)
                        say("(live: the running task was cancelled by what you said)")
                    update = getattr(msg, "session_resumption_update", None)
                    if update is not None and getattr(update, "new_handle", None) and getattr(update, "resumable", True) is not False:
                        convo.handle = update.new_handle  # kept in memory: lets a reset connection carry on the same conversation
                    if getattr(msg, "go_away", None) is not None:
                        if convo.handle:
                            say("(live: Google is resetting the connection: carrying on in a new one)")
                            convo.lost = "go_away"
                            return
                        say("(live: Google is closing this session soon)")
                        convo.deadline = self.clock()
            except asyncio.CancelledError:
                raise
            except Exception as err:
                if not convo.lost:  # the sender may have noticed the same drop first
                    convo.lost = self._dropped(convo, err)
                return
            await asyncio.sleep(0.01)

    def _dropped(self, convo, err):
        """The connection failed. Returns why, so it gets replaced; raises when the caller should give up (nothing was said
        yet and there is nothing to resume: the Whisper path takes your request instead)."""
        why = describe(err)
        geminilog.record("live", why)
        convo.failures += 1
        if self.net_check is not None and not self.net_check():
            self.lost_internet = True
            raise err  # no retries: the PC takes over now
        read = convo.request is not None and web_lookup.in_request(convo.request) is not None and not convo.request.spoken
        if read and ("429" in why or "503" in why or "RESOURCE_EXHAUSTED" in why):
            raise err  # never back to a model that just said it is busy: the page's text is answered from on this PC
        if convo.failures > ERROR_RECONNECTS or not (convo.handle or convo.got_anything or convo.actions):
            raise err
        return why

    def _tool_task_done(self, task, convo):
        convo.tool_tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            convo.error = task.exception()  # same effect as before: the conversation ends and the error is reported

    async def _watch_internet(self, convo, say):
        """A dead connection can stay silent for a long time. Two failed checks in a row (about 2 s) end the conversation."""
        misses = 0
        while not convo.done:
            await asyncio.sleep(0.5)
            misses = 0 if await asyncio.to_thread(self.net_check) else misses + 1
            if misses >= 2:
                say("(live: the internet is gone: switching to this PC)")
                self.lost_internet, convo.error, convo.done = True, ConnectionError("no internet"), True

    async def _reconnect(self, convo, types, say):
        """Replace the connection: resume it (tried again for RESUME_LIMIT seconds), else open a fresh one with a short recap."""
        convo.reconnect = True
        convo.reconnects += 1
        if convo.lost != "go_away":
            say(f"(live: the connection broke: {convo.lost}. Reconnecting)")
        status.publish("reconnecting")
        try:
            await asyncio.wait_for(convo.cm.__aexit__(None, None, None), 3.0)
        except Exception:
            pass
        last, began = None, self.clock()
        attempts = [(d, convo.handle) for d in (0.0, *self.retry_delays)] if convo.handle else []
        for delay, handle in attempts + [(0.0, None)]:
            if handle and self.clock() - began + delay > RESUME_LIMIT:
                continue
            await asyncio.sleep(delay)
            recap = "" if handle else self._recap(convo)
            if not handle and convo.camera is not None and convo.camera.watching:
                recap += "\n" + camsight.NOTE
            try:
                convo.cm, convo.session = await asyncio.wait_for(
                    self._open(lambda lang: live_config(types, self.tool_list, handle, recap, language=lang), say), CONNECT_TIMEOUT)
            except Exception as err:
                last = describe(err)
                say(f"(live: {'resume' if handle else 'fresh session'} failed: {last})")
                geminilog.record("live", last)
                continue
            if await self._only_noise(convo):
                say("(live: the sound kept from the old line holds no words: nothing is sent again)")
                convo.spoke_at = float("-inf")
                self._sent.clear()
            again = self._again(convo)
            self._carry_on(convo, say, fresh=handle is None)
            # WHY: with nothing owed to you, a new line says "I'm still here" to the silence, and that kept it open until
            # the time limit (07:52 on 27 December)
            convo.mute = not (again or convo.user_text.strip() or convo.tools_active or convo.truth or convo.relay
                              or self._owes_answer(convo))
            if again:
                convo.again, convo.window_from = again, self.clock()
                self._sent.extend(piece for piece in again if isinstance(piece, bytes))  # until they are answered
                say("(live: giving the new line what you said and got no answer to)")
            return
        raise RuntimeError(f"could not reconnect: {last}")

    # --- nothing you said is lost with the line ---
    async def _only_noise(self, convo):
        """No words from Google, only a sound the voice detector took for speech: this PC listens before it is sent again."""
        if self.transcribe is None or convo.user_text.strip() or convo.spoke_at < convo.turn_from or convo.phrase_ok:
            return False
        try:
            return await asyncio.to_thread(self._hear, b"".join(list(self._sent))) == ""
        except Exception:
            return False  # could not listen: send it, as before

    def _owed(self, convo):
        """You said something in this exchange that has no answer yet, and nothing was done for it (that is never done twice)."""
        return bool((convo.user_text.strip() or convo.spoke_at >= convo.turn_from) and not convo.generated
                    and not (convo.tools_active or convo.turn_actions or convo.local_handled or convo.ending or stopflag.is_stopped()))

    def _again(self, convo):
        """What the new line must be sent: the sound of your unanswered words, or a request for the rest of a half answer."""
        if not self._owed(convo):
            return []
        if convo.model_text.strip():
            return [_REST.format(asked=convo.user_text.strip()[-300:].replace('"', "'"), said=convo.model_text.strip()[-300:].replace('"', "'"))]
        words = list(self._sent)
        self._sent.clear()
        convo.user_text, convo.local_from, convo.checked_len, convo.text_at_stop, convo.local_due = "", 0, 0, 0, None  # Google writes it down again
        return words

    def _spoken_part(self):
        """Your unanswered words for this PC's recorder: the last 10 s, without the quiet in front."""
        sound = [np.frombuffer(piece, dtype=np.int16).astype(np.float32) / 32768.0 for piece in list(self._sent)[-80:]]
        levels = [float(np.abs(piece).mean()) if len(piece) else 0.0 for piece in sound]
        first = next((i for i, level in enumerate(levels) if level > 0.3 * max(levels)), 0)
        return sound[max(0, first - 3):]

    def _chat_so_far(self):
        """For a new session in the middle of a chat (the line dropped, or this PC answered for a while)."""
        if self.carry_on is None or time.monotonic() - self.carry_on > config.CONTEXT_IDLE_SECONDS:
            return ""
        said = memory.recent_messages(8)
        lines = [f"{'User' if role == 'user' else 'You'}: {text[:300]}" for role, text in said]
        return "\n".join([" The connection dropped and this is a new one. Do not greet again. The last exchanges:", *lines]) if lines else ""

    def _recap(self, convo):
        """What a new session needs to know about the old one."""
        pairs = list(self._history)
        if convo.user_text.strip():
            pairs.append((convo.user_text.strip(), convo.model_text.strip()))
        short = " Answer in one short sentence: the user asked for shorter answers." if convo.shorter else ""
        if not pairs and not convo.actions:
            return short
        lines = [" The connection dropped and this is a new one. Do not greet again. The last exchanges:"]
        lines += [f"User: {u[:300]} | You: {m[:300] or '(no answer yet)'}" for u, m in pairs[-4:]]
        recent = [f"{n}({a})" for at, n, a in convo.actions if self.clock() - at < ACTION_MEMORY]
        if recent:
            lines.append("Already started on the PC, maybe done: " + ", ".join(recent[-8:]) + ". Do NOT run these again.")
        return "\n".join(lines) + short

    def _carry_on(self, convo, say, fresh):
        now = self.clock()
        convo.blocked = {(n, a) for at, n, a in convo.actions if now - at < ACTION_MEMORY}
        convo.block_all = fresh and convo.turn_actions > 0
        convo.generation += 1
        if fresh:
            convo.gate.clear()
            convo.outbox.clear()  # the new session never asked for these
            convo.handle = None
            if convo.tools_active == 0:
                self._finish_turn(convo, say)  # the old server turn will never end
            convo.drop_audio, convo.local_handled, convo.local_answer, convo.local_due, convo.keep_local = False, False, "", None, 0
            convo.claimed = False
            convo.audio_seen = False
        if convo.tools_active == 0:
            convo.turn_done, convo.quiet_since, convo.deadline = True, None, None  # the countdown starts again
        convo.reconnect = False
        status.publish("listening")
        say(f"[live] {'new session' if fresh else 'resumed'} (reconnect {convo.reconnects}) on {self.model}")

    def _leaked(self, player, convo, say):
        """His own words came back although they were taken out. Twice: the speakers are too loud for it, and the old rule returns."""
        if getattr(player, "on_sound", None) is None or not (player.busy() or self._reading):
            return
        self._leaks += 1
        if self._leaks >= 2 and convo.source is not None and convo.source.echo is not None:
            say("(live: his own voice comes back through the microphone, so it is shut while he talks from now on)")
            convo.source.echo = None

    async def _on_content(self, content, player, convo, say):
        if getattr(content, "interrupted", False):
            say(f"[live] Google sent 'interrupted' after: {convo.model_text.strip()[-60:]!r}")
            interruptlog.log("interrupted", trigger="Google sent interrupted", heard=convo.model_text.strip()[-200:])
            convo.cut_by_google = True
            # Gemini heard something while it was answering. What it already sent still plays: only YOU stopping him cuts it.
            convo.drop_audio = False  # the old answer is over: the next audio is the new one
        it = getattr(content, "input_transcription", None)
        if it is not None and it.text and _norm(convo.gate.text) == "it":
            convo.gate.clear()
        if it is not None and it.text and not convo.headphones and self.is_echo(it.text, self.his_words(convo)):
            say(f"(live: dropped {it.text.strip()!r}: that is his own voice coming back through the mic)")
            self._leaked(player, convo, say)
            it = None
        if it is not None and it.text:
            again = convo.answer_again + it.text
            if request.same_answer(again):  # your "no" again: it belongs to the request that asked, and starts nothing
                say(f"(live: {it.text.strip()!r} is your answer, written down again)")
                convo.answer_again, it = again, None
            else:
                it.text, convo.answer_again = again, ""
                request.new_words()
        if it is not None and it.text:
            if _foreign(it.text):
                it.text = await self._in_your_alphabet(it.text, convo, say)
            if convo.tools_active or confirm.is_asking():
                confirm.heard_no(it.text)
            convo.mute = False
            convo.bye_due = convo.bye_said = convo.bye_heard = False  # new words from you
            if identity.is_custom():
                it.text = identity.heard(it.text)
            convo.got_anything = True
            if convo.over and re.search(r"\w", it.text) and (player.busy() or self._reading):  # not a late word of your question
                self._talked_over(convo, player, say)
            self._not_finished(convo, say)
            self._meter(convo, say)
            convo.finished_for_you = False  # new words from you: the next half answer may be finished once too
            convo.truth = convo.relay = None  # you are talking: that line is over
            convo.promise_due, convo.nudged = None, False
            convo.owed = None
            convo.asked_himself = convo.prompted = False
            now = self.clock()
            # WHY not on every late scrap of transcript: it would let Gemini run what the PC has just done
            if (convo.claimed and not convo.local_running and re.search(r"[a-z0-9]", it.text, re.I)
                    and (convo.turn_done or convo.last_voice_at > convo.claimed_at or now - convo.claimed_at > 1.5)):
                convo.claimed = convo.local_handled = False
            if convo.stage is not None and (convo.stage["spoken"] is not None or convo.stage["done"] is not None):
                stages.write(convo.stage)
                convo.stage = None
            end = convo.last_voice_at if now - convo.last_voice_at < 3.0 else now
            if convo.stage is None:
                convo.stage = stages.new(end)
            elif convo.stage["call"] is None:
                convo.stage["end"] = end
            convo.block_all = False  # you have spoken since the reconnect: what he does now is for these words
            if not convo.user_text.strip():
                convo.game_refused = False  # a new question
            if not convo.user_text.strip() and convo.request is not None:
                convo.request.heard_from = len(convo.request.results)  # a look made for earlier words is not a look for these
                if getattr(convo.request, "unsolved", False):
                    convo.request.figures, convo.request.unsolved = None, False
            convo.user_text += it.text
            if re.search(r"[a-z0-9]", it.text, re.I):
                convo.owed_since = now
            self._look_now(convo, say)
            if convo.unchecked_since is None:
                convo.unchecked_since = now
            if not convo.turn_confirmed:
                convo.real = None
            # your next words undo what the model decided about the turn before (the end, the hold)
            if (convo.ending or convo.window) and convo.turn_no > convo.control_turn and re.search(r"[a-z0-9]", it.text, re.I):
                if convo.ending:
                    say("[live] you carried on: the conversation stays open")
                convo.ending, convo.window, convo.stray = False, None, False
            job = convo.job
            if job is not None and convo.request is job.req and now - job.started > 1.5:
                trace.finish(convo.request, "live")  # words said while the job runs are not the job's words
                convo.request, convo.answer_due = None, None
            if convo.request is not None:
                # WHY: Google can write your words down after the tool ran. Those are this request's own: dropping it here left
                # "closed" with nothing to back it ("I can't confirm", 2 January)
                late = not convo.request.words and not convo.turn_done
                if not late and (convo.answered or getattr(convo.request, "taken", False) and convo.request.judged):  # new words after that request: it keeps its own tools, but it is no longer "the" request
                    self._release(player, convo, say)
                    trace.finish(convo.request, "live")
                    convo.request, convo.answer_due = None, None
                else:
                    convo.request.words = convo.user_text.strip()
            if self.captions is not None:
                self.captions.live_heard(convo.user_text[convo.text_at_stop:], final=False)  # shows as it arrives, no delay needed
            convo.turn_done = False
            convo.quiet_since = None
            if stopflag.is_stop_phrase(convo.user_text[convo.text_at_stop:]) and not stopflag.is_stopped():
                stopflag.request_stop("you said stop", self.clock())  # slower backup (needs the transcript); the local detector is the fast one
            else:
                self._clear_stop_if_new_instruction(convo)
            convo.deadline = None
            convo.last_user_text_at = self.clock()
            if not convo.local_handled and (self.local_handler or self._cut):
                convo.local_due = self.clock() + config.LIVE_LOCAL_SETTLE  # only when the words stop coming: "open youtube" may continue "and search cats"
            status.publish("thinking")
        ot = getattr(content, "output_transcription", None)
        turn = getattr(content, "model_turn", None)
        audio = [p.inline_data.data for p in (turn.parts or []) if p.inline_data and p.inline_data.data] if turn is not None else []
        text = ot.text if ot is not None and ot.text else ""
        if convo.mute and (text or audio) and convo.relay is None and not convo.tools_active:
            text, audio = "", []  # said to nobody, on a new connection
        # WHY: after the goodbye tool Google sometimes answers the same words a second time (29 December, three times)
        if convo.bye_said and (text or audio) and not (convo.relay or convo.truth or convo.owed or convo.tools_active):
            if text:
                say(f"(live: not saying a second goodbye: {text.strip()[:60]!r})")
            text, audio = "", []
        # WHY: the rest of a refused answer ("remains knight to g5") came after the refusal and went through
        if convo.game_refused and (text or audio) and convo.relay is None:
            if text:
                say(f"(live: not saying the rest of a refused answer: {text.strip()[:60]!r})")
            text, audio = "", []
        if text or audio:
            text, audio = convo.gate.feed(text, audio, self.clock())
            if convo.gate.sounded and _norm(text) == "on it" and not (convo.drop_audio or convo.local_handled or convo.claimed):
                for data in audio:  # its first half is already out: never stop in the middle
                    self._play(data, player, convo, say)
                convo.model_text += text
            elif _norm(text) == "on it" and convo.relay is None:
                convo.model_text += text  # kept: a promise with no tool call is still acted on
                convo.got_anything = convo.own_ack = True
            else:
                if text:
                    convo.own_ack = False
                if not convo.own_ack:  # the rest of his "On it." can arrive after its words
                    self._on_voice(text, audio, player, convo, say)
        if getattr(content, "generation_complete", False):
            convo.generated = True
        if getattr(content, "generation_complete", False) and not convo.pc_hold:
            # all his words are here (turn_complete only comes after the playing time): check them now, then play
            self._catch_own_question(convo, say)
            self._release(player, convo, say)
        if getattr(content, "turn_complete", False):
            convo.own_ack = False
            if convo.local_due is not None and self.local_matcher is not None:  # Google says you have finished: no need to wait
                self._local_due(convo, player, max(self.clock(), convo.local_due), say)
                if convo.naming:  # the turn must not be closed while this PC is still listening to the name
                    while convo.naming:
                        await asyncio.sleep(0.02)
                    self._local_due(convo, player, max(self.clock(), convo.local_due or 0.0), say)
            self._on_voice(*convo.gate.end_turn(), player, convo, say)
            if convo.job is not None and not convo.ending and not convo.decision:
                self._replace_job(convo, say)
            self._catch_own_question(convo, say)
            self._release(player, convo, say)
            if convo.end_asked == convo.turn_no and not convo.ending and self._may_end(convo):
                say(f"[live] ending, because you said: {convo.user_text.strip()[:120]!r}")
                convo.ending, convo.ending_at, convo.decision, convo.control_turn = True, self.clock(), "end", convo.turn_no
            convo.releasing = convo.repeat = convo.cut_claim = False
            if convo.ask_plain:
                convo.ask_plain = False
                try:
                    await convo.session.send_realtime_input(text=_NO_CLAIM)
                    convo.plain_due = self.clock() + self.no_answer_seconds
                except Exception:
                    self._have_said(convo, claims_check.NOT_DONE)
            req = convo.request
            if req is not None:
                if req.handed_back and not convo.tools_active and not convo.outbox and not _PREAMBLE.match(convo.model_text):
                    req.final = True
                if convo.truth:
                    req.final = True
                if convo.relay is not None and convo.relay["started"]:
                    req.final = True
                if convo.model_text.strip():
                    req.spoken.append(convo.model_text.strip())
                    convo.acked = True
                convo.answered = True
            convo.answer.complete = True
            if self._turn is not None:
                self._turn["closed"] = True
            if convo.keep_local:  # the end of the answer you cut: Gemini's reply to "continue" is still to come
                convo.keep_local -= 1
                return
            await self._finish_half(convo, say)
            if req is not None:
                req.agreed = False
            convo.drop_audio = False
            convo.blocked = set()  # the answer after a reconnect is over: asking for the same thing again is allowed
            if convo.relay is not None and convo.relay["started"]:
                if convo.relay["recorded"]:
                    convo.model_text = ""  # already in the log: this was only the voice
                convo.told, convo.relay = convo.relay["line"], None
            if not convo.local_handled and not convo.claimed and convo.relay is None:
                if convo.asked_himself:
                    convo.promise_due = self.clock()  # prompt for the tool now
                else:
                    self._check_promise(convo)
            if convo.local_handled:
                if convo.local_answer:
                    convo.model_text = convo.local_answer
                convo.local_handled, convo.local_answer, convo.local_due = False, "", None
            self._ask_ending(convo, say)
            if convo.ending and convo.model_text.strip() and not convo.tools_active:
                convo.bye_heard = True
            if convo.bye_due and convo.model_text.strip():
                convo.bye_due, convo.bye_said = False, True
            self._finish_turn(convo, say)
            convo.camera_asked = convo.screen_asked = False
            convo.audio_seen = False
            if (req is not None and req.handed_back and not req.final and not req.stopped and not convo.tools_active and not convo.outbox
                    and not convo.truth and convo.relay is None and convo.promise_due is None and all(_PREAMBLE.match(x) for x in req.spoken)):
                convo.answer_due = self.clock() + self.no_answer_seconds  # it did something and said nothing: one sentence is owed
            # the line stays open for a follow-up: _countdown closes it idle_seconds() after the last word is really spoken
            convo.turn_done, convo.quiet_since = True, None
            convo.deadline = None
            status.publish("listening")

    def _look_now(self, convo, say):
        """Your words are about the camera or the screen: a fresh picture goes now, before he answers (code, not the model)."""
        words = self._utterance(convo)
        cam = convo.camera
        if not convo.camera_asked and cam is not None and camsight.asks_camera(words) and (cam.watching or camera.status()["on"]):
            convo.camera_asked = True
            threading.Thread(target=cam.asked, daemon=True, name="camera-asked").start()
        elif not convo.screen_asked and convo.sight is not None and screenread.is_screen_question(words):
            convo.screen_asked = True
            threading.Thread(target=convo.sight.look_now, daemon=True, name="screen-asked").start()

    def _blind(self, convo) -> bool:
        """You asked what the camera sees and no fresh picture has reached him, by the stream or by camera_look."""
        return convo.camera_asked and convo.camera is not None and "camera_look" not in convo.acting and not convo.camera.can_see()

    def _meter(self, convo, say):
        """New words from you: time this turn from them (data/live-turns.csv)."""
        turn = self._turn
        if turn is not None and (turn["closed"] or turn["route"] == "local") and (turn["first"] is not None or turn["trips"]) \
                and not (convo.tools_active or convo.outbox):
            turnlog.write(turn, say, self.clock())
            turn = self._turn = None
            convo.acked_clip = False
        if turn is None:
            turn = self._turn = turnlog.new(self.clock())
            convo.acked_clip = False
        if turn["first"] is None:
            turn["words"], turn["closed"] = self.clock(), False

    async def _finish_half(self, convo, say):
        """A reply that stopped half way, not by you: log it and have him finish the sentence, once."""
        cut, generated = convo.cut_by_google, convo.generated
        convo.cut_by_google = convo.generated = False
        text = convo.model_text.strip()
        req = convo.request
        if (convo.drop_audio or convo.local_handled or convo.claimed or convo.tools_active or convo.outbox or stopflag.is_stopped()
                or (req is not None and req.stopped) or not half_way(text, cut, generated)):
            return
        say(f"(live: that reply ended half way: {text[-60:]!r})")
        interruptlog.log("unfinished", trigger="Google sent interrupted" if cut else "the reply ended without finishing", heard=text[-200:])
        if convo.finished_for_you:
            return
        convo.finished_for_you = True
        try:
            await convo.session.send_realtime_input(text=_FINISH.format(tail=text[-80:].replace('"', "'")))
        except Exception as err:
            say(f"(live: could not ask him to finish it: {describe(err)})")

    def _block_claim(self, player, convo, say, kind) -> bool:
        """A "done" with nothing run behind it: True when handled here. Never "I tried": nothing was."""
        req = convo.request
        if (kind not in ("act", "shut", "save", "remove", "send", "note") or convo.tools_active
                or req is not None and any(name not in claims_check._LOOKING for name, _r in req.results)):
            return False
        say("(live: not saying a claim with nothing run behind it)")
        player.clear()
        convo.held, convo.held_text, convo.held_since = [], "", None
        convo.cut_claim = True
        ends = list(re.finditer(r"[.!?](?=\s|$)", convo.model_text))  # the sentences already finished stay
        convo.model_text = convo.model_text[:ends[-1].end()] if ends else ""
        if convo.plain_due is None:
            convo.ask_plain = True
        else:
            convo.plain_due = None
            self._have_said(convo, claims_check.NOT_DONE)
        return True

    def _on_voice(self, text, audio, player, convo, say):
        """His words and sound, as they may go on: play them, hold them to be checked whole, or drop them."""
        if (not text and not audio) or (convo.claimed and convo.relay is None) or (convo.cut_claim and convo.relay is None):
            return
        if text and convo.relay is None and _said_again(convo.model_text + text, convo.told):
            say(f"(live: not saying our last line a second time: {convo.told[:60]!r})")
            player.clear()
            convo.held, convo.held_text, convo.held_since, convo.drop_audio = [], "", None, True
            return
        new_words = False
        if convo.pc_hold and not self._maybe_pc(convo):
            self._release(player, convo, say)  # what was held goes first
        if text and not convo.local_handled:
            convo.got_anything = True
            if convo.relay is not None:
                convo.relay["started"] = True
            mode = self._voice_mode(convo)
            if mode == "hold":
                convo.held_text += text
                convo.held_at = self.clock()
                if convo.held_since is None:
                    convo.held_since = self.clock()
            elif mode == "play":
                # the rest of an agreed answer may only add to it: the same sentence again is a second answer
                if (getattr(convo.request, "agreed", False) and convo.model_text.rstrip().endswith((".", "!", "?"))
                        and len(text.split()) >= 3 and convo.request.already_said(text)):
                    say(f"(live: not saying that again: {text.strip()[:60]!r})")
                    convo.cut_claim = True
                    return
                pattern = _PLAN if convo.request is not None else _TOOL_NAMES
                unproven = claims_check.unproven(convo.request, convo.model_text + text, convo.user_text)
                if unproven and self._block_claim(player, convo, say, unproven):
                    return
                if unproven and not claims_check.unproven(convo.request, convo.model_text, convo.user_text):
                    say(f"(live: not saying {(convo.model_text + text).strip()[-60:]!r}: nothing was run)")
                    player.clear()
                    convo.drop_audio = True
                    self._have_said(convo, claims_check.line(convo.request, unproven))
                if convo.relay is None and claims_check.unlooked(convo.request, convo.model_text + text) and self._skipped(convo, convo.model_text + text):
                    say(f"(live: not saying {(convo.model_text + text).strip()[-60:]!r}: nothing looked at the screen)")
                    player.clear()
                    convo.drop_audio = True
                    convo.owed, convo.promise_due = (_READ_IT, NOT_LOOKED, "nothing looked at the screen"), self.clock()
                claims = convo.relay is None and checkpoint.person_help(convo.model_text + text)
                if claims and not checkpoint.person_help(convo.model_text):
                    self._have_said(convo, checkpoint.NO_CHESS)
                    convo.game_refused = True
                asked = self._asked_words(convo) or convo.user_text
                if not claims and convo.relay is None and checkpoint.unproven_verdict(convo.request, asked, convo.model_text + text):
                    claims = True
                    if not checkpoint.unproven_verdict(convo.request, asked, convo.model_text):
                        self._have_said(convo, checkpoint.NOT_CHECKED)
                if claims or pattern.search(convo.model_text + text) or _COORDS.search(convo.model_text + text):  # streaming: cut it off
                    player.clear()
                    if convo.tools_active or convo.outbox:
                        convo.acked = True  # a plan instead of "On it.": no more talk until the result
                    else:
                        convo.drop_audio = True
                if conversation.NAME in convo.model_text + text:  # its own switch is never said, nor written down
                    player.clear()
                    ends = list(re.finditer(r"[.!?](?=\s|$)", convo.model_text))
                    convo.model_text = convo.model_text[:ends[-1].end()] if ends else ""
                    convo.cut_claim = True
                    return
                convo.model_text += text
                convo.answer.text = convo.model_text
                convo.plain_due = None  # the reply we asked for is here
                if convo.relay is None and not claims and not _PREAMBLE.match(convo.model_text):
                    convo.truth = None  # his own answer got there first: the waiting line is not said as well
                new_words = True
        for data in audio:
            self._try_resume(convo, player, say)  # Gemini answered "continue" before the words settled
            if convo.local_handled:
                continue
            convo.answer.audio += data  # kept even when dropped after a stop: "continue" needs the whole answer
            if convo.drop_audio:
                continue
            convo.answer_due = None  # he is saying how it went
            if convo.relay is not None:
                convo.relay["started"] = True
            mode = self._voice_mode(convo)
            if mode == "hold":
                convo.held.append(data)
                convo.held_at = self.clock()
                if convo.held_since is None:
                    convo.held_since = self.clock()
            elif mode == "play":
                if convo.tools_active or convo.outbox:
                    if convo.request is not None:
                        convo.ack_bytes += len(data)
                self._play(data, player, convo, say)
        if new_words and self.captions is not None and not convo.drop_audio:
            # shown when this part of the voice starts playing (after this message's own audio is queued), not when Google's text arrives
            convo.caption_queue.append((max(self.clock(), convo.last_chunk_start), convo.model_text))

    def _finish_turn(self, convo, say):
        """Print and save what was said (so the next question, even by the Whisper path, remembers it)."""
        try:
            self._confirm_due(convo, self.clock(), say, ending=True)  # before the audio is let go
        except RuntimeError:  # no loop to listen on: leave it unchecked
            pass
        self._recent.clear()  # the next exchange starts with fresh audio
        self._sent.clear()
        convo.turn_from = self.clock()
        user, model = convo.user_text.strip(), convo.model_text.strip()
        if model:
            convo.owed_since = None  # answered
        model = claims_check.honest(convo.request, model, user)  # history must not remember a claim that was not said
        if user:
            hearing.note(user)  # "no, I said X" teaches what the sentence before it meant
        if model:  # it may still be playing: his_words() needs it until 3 s after
            self._spoken_text = model
            self._spoken_until = max(convo.play_end, self.clock()) + 3.0
        if user or model:
            if user:
                say(f"You: {user}")
            if model:
                say(f"Jarvis: {model}")
            if user and model and convo.request is None:  # no tool: the whole request is this turn
                trace.write(None, user, model, "live")
            if user and model:
                asked = convo.request is not None and convo.request.asked
                memory.save_message("user", user, asked)  # action flag: this exchange asked a yes/no
                memory.save_message("model", model, asked)
                self._history.append((user, model))
                mistakes.note(user, model)  # so a correction knows what it was about
                convo.exchanges += 1
        if user:
            conversation.log(user, convo.decision or "keep talking", self._window(convo))
        convo.decision = ""
        convo.last_words = user or convo.last_words
        if user:  # a turn that did a job is never a goodbye, so its words are not kept for a late "end"
            job = convo.turn_actions or convo.job_said[0] == convo.turn_no or convo.local_turn == convo.turn_no
            job = job or (convo.request is not None and convo.request.acted())
            convo.finished = ("" if job else user, self.clock(), convo.turn_no)
        convo.named = None
        convo.user_text, convo.model_text = "", ""
        convo.answer, convo.local_from = _Answer(), 0
        convo.turn_confirmed, convo.checked_len, convo.unchecked_since = False, 0, None
        convo.turn_no += 1
        convo.text_at_stop = 0
        convo.turn_actions = 0

    # --- one request, one answer ---
    def _still_pausing(self, convo):
        """True while his first words of a chat answer must wait: you were speaking a moment ago and may only have paused."""
        now = self.clock()
        if config.LIVE_PAUSE_GRACE <= 0 or convo.request is not None or convo.relay is not None:
            return False
        if convo.waiting:
            return True  # keep the order: it all goes out together
        return not convo.audio_seen and now - convo.last_voice_at < self._grace(convo)

    def _grace(self, convo):
        """How long you must have been quiet: short after a finished sentence, long while it may go on."""
        words = self._utterance(convo)
        if _OPEN_END.search(words):  # "Can you open the": the name is still coming
            return max(OPEN_GRACE, config.LIVE_PAUSE_GRACE)
        if sentence_done(words):
            return min(config.LIVE_DONE_GRACE, config.LIVE_PAUSE_GRACE)
        return config.LIVE_PAUSE_GRACE

    def _flush_waiting(self, convo, player, say):
        now = self.clock()
        if not convo.waiting or (now - convo.last_voice_at < self._grace(convo) and now - convo.waiting_since < max(PAUSE_HOLD_MAX, self._grace(convo))):
            return
        held, convo.waiting = convo.waiting, []
        for data in held:
            self._play(data, player, convo, say, waited=True)

    def _not_finished(self, convo, say):
        """New words while his answer was waiting: you had only paused, so that half answer is not played."""
        if not convo.waiting or convo.last_voice_at <= convo.waiting_since:
            return  # late words for what he is already answering
        say("(live: you had not finished: that half answer is not played)")
        convo.waiting, convo.caption_queue = [], []
        convo.drop_audio = convo.drop_audio or convo.waiting_turn == convo.turn_no

    def _ack(self, convo, player, calls, say):
        """A tool was called. A slow one, and nothing said yet: "On it." at once, in the Live voice (never the local one)."""
        if convo.waiting:  # he has spoken and it was only waiting for you to go quiet: a tool call means you had finished
            held, convo.waiting = convo.waiting, []
            for data in held:
                self._play(data, player, convo, say, waited=True)
        convo.own_ack = False
        if any(fc.name in SLOW_TOOLS or (fc.name == "pc_steps" and len((fc.args or {}).get("steps") or ()) >= 3) for fc in calls):
            self._say_on_it(convo, player, say)

    def _hold_due(self, convo, player, now, say):
        """The answer has not started and will not soon: a job still running, or a lookup you have finished asking for."""
        if convo.acked_clip or not self.ack_clip:
            return
        waited = now - max(convo.last_voice_at, convo.last_user_text_at or float("-inf"))
        if convo.request is not None:
            working = convo.tools_active or convo.outbox or convo.answer_due is not None
            if not working or waited < ACK_AFTER or not convo.acting - QUICK_TOOLS:
                return
        else:
            words = self._utterance(convo)
            if (waited < ACK_QUIET or not words or convo.local_due is not None
                    or not (web_lookup.lookup_job(words) or web_agent.web_job(words))):
                return
        self._say_on_it(convo, player, say)

    def _heard_you(self, convo, player, now):
        """Not answered shortly after you finished: one soft tick, so you know he heard you."""
        if convo.cued_turn == convo.turn_no or not convo.user_text.strip() or convo.answer.started is not None:
            return
        waited = now - max(convo.last_voice_at, convo.last_user_text_at or float("-inf"))
        if not CUE_AFTER <= waited <= CUE_LATEST:
            return
        if (player.busy() or self._reading or self._local_talking or convo.acked_clip or confirm.is_asking() or stopflag.is_stopped()
                or convo.local_handled or convo.ending or quiet.muted()):
            return
        convo.cued_turn = convo.turn_no
        self.soft_cue()

    def _say_on_it(self, convo, player, say):
        """Once per request, and only into silence: it never cuts into an answer or stands in for one."""
        if (not self.ack_clip or convo.acked_clip or convo.claimed or convo.local_handled or convo.ending
                or convo.answer.started is not None or convo.held or convo.waiting or convo.truth or convo.relay or player.busy()
                or self._reading or self._local_talking or stopflag.is_stopped() or confirm.is_asking()
                or (convo.request is not None and convo.request.spoken and not convo.answered)):
            return
        convo.acked_clip = convo.acked = True
        self._play_clip(convo, player, self.ack_clip, config.LIVE_ACK_TEXT, say)

    def _play_clip(self, convo, player, clip, line, say):
        """A saved line goes into the same queue as his answers, so whatever comes next follows it."""
        now = self.clock()
        convo.play_end = max(now, convo.play_end) + len(clip) / (2.0 * RECV_RATE)
        self._said.append((now, _norm(line)))
        player.write(clip)
        self._last_audio_end = now
        self._heard_sound(convo, say)

    def _heard_sound(self, convo, say):
        """The first sound of a turn has been handed to the speaker."""
        turn = self._turn
        if turn is not None and turn["first"] is None:
            turn["first"] = self.clock()
            say(f"[live] first sound {turn['first'] - turn['words']:.2f}s after your last transcribed word")

    def _play(self, data, player, convo, say, waited=False):
        if self._reading or self._local_talking:
            return  # one voice at a time
        if not waited and self._still_pausing(convo):
            if not convo.waiting:
                convo.waiting_since, convo.waiting_turn = self.clock(), convo.turn_no
            convo.waiting.append(data)
            convo.deadline = None
            return
        if not convo.audio_seen:
            convo.audio_seen = convo.got_anything = True
            convo.first_audio_at = self.clock()
        convo.deadline = None
        convo.turn_done = False
        convo.owed_since = None
        stage = convo.stage
        if stage is not None and stage["spoken"] is None and (stage["call"] is None or stage["done"] is not None):
            stage["spoken"] = self.clock()  # "On it." before the tool is done is not the answer
        status.publish("speaking")
        start = max(self.clock(), convo.play_end)
        convo.last_chunk_start, convo.play_end = start, start + len(data) / (2.0 * RECV_RATE)  # 16-bit mono
        player.write(data)
        self._last_audio_end = self.clock()
        self._heard_sound(convo, say)
        if self._turn is not None:
            self._turn["end"] = convo.play_end
        if convo.answer.started is None:
            convo.answer.started = start
        convo.answer.ends, self._last_answer = convo.play_end, convo.answer

    def _speakable(self, convo, text):
        """`text` as it may be said: the shared checkpoint (jarvis/checkpoint.py)."""
        if convo.request is not None:
            convo.request.strict = True
        return checkpoint.clean(convo.request, text)

    def _voice_mode(self, convo):
        """What to do with his voice now: "play", "hold" (decide when the answer is whole) or "drop"."""
        if convo.relay is not None:
            return "hold"  # the line we asked him to say: checked whole before it is played
        if convo.nudged:
            return "drop"  # prompted for a tool: words instead of one are not an answer
        if getattr(convo.request, "agreed", False) and not convo.tools_active and not convo.outbox:
            return "play"
        if getattr(convo.request, "taken", False) and convo.looking is not convo.request:
            return "drop"  # one answer: the loop gives it
        if self._to_judge(convo):
            return "hold"  # one mouth: nothing about a job is played before a fresh look has agreed
        if self._maybe_pc(convo):
            convo.pc_hold = True
            return "hold"  # the PC may answer these words itself: not one word of his first
        if self._skipped(convo):
            return "hold"
        req = convo.request
        if req is not None and req.final and not convo.tools_active and not convo.outbox:
            return "drop"  # one request, one answer: this one has had it
        if not convo.releasing and checkpoint.asks_move(self._asked_words(convo) or convo.user_text):
            return "hold"  # checked whole: the sound of a verdict can arrive before its words
        if self._blind(convo) and not convo.releasing:
            return "hold"  # checked whole: he may not describe what he cannot see
        if claims_check.asks_write(convo.user_text) and not convo.releasing:
            return "hold"  # "saved" and "sent" are checked against the tools before one word is played
        acted = req is not None and (req.figures or any(name not in REPEATABLE or name in _CHECK_FIRST for name in convo.acting))
        if not (acted or (convo.screen_seen and req is not None)):  # WHY req: plain chat after a PC job was held 5 s
            return "play"  # no action behind this: answers stream exactly as before
        if convo.repeat:
            return "drop"
        if convo.tools_active or convo.outbox:  # still working: "On it." once, nothing else
            return "play" if not convo.acked and convo.ack_bytes < ACK_SECONDS * 2 * RECV_RATE else "drop"
        return "play" if convo.releasing else "hold"

    def _asked_words(self, convo) -> str:
        """Your words for the job in hand. WHY not only this turn's: Google can end its turn between your words and the tool's
        answer, which empties them; then no check on what you asked for ever ran (29 December: "Click the right answer")."""
        req = convo.request
        return convo.user_text.strip() or (req.words if req is not None and req.calls else "")

    def _skipped(self, convo, sentence=""):
        """What your words needed and no tool has done: (prompt, honest line, why), else None.
        A screen question answered with no look is from an earlier picture; "click it" answered by only reading is not done."""
        words, req = self._asked_words(convo), convo.request
        if convo.tools_active:
            return None
        names = set(self.tools) if self.tool_list is None else {getattr(t, "__name__", "") for t in self.tool_list}  # None = all of them, as on the PC
        if convo.camera_asked:
            from .tools import camera_tool
            if ("camera_look" in names and convo.camera is not None and camera_tool.just_on(convo.camera)
                    and (req is None or not any(n == "camera_look" for n, _result in req.results))):
                return _LOOK_THROUGH, NOT_SEEN, "the camera was not looked through"
            return None
        if not config.PC_CONTROL:
            return None
        if ((req is None or not req.calls) and "pc_read_screen" in names and _THE_SCREEN.search(words)
                and screenread.is_screen_question(words)):
            return _READ_IT, NOT_LOOKED, "the screen was not read"
        if "pc_read_screen" in names and claims_check.unlooked(req, sentence or f"{convo.model_text} {convo.held_text}"):
            return _READ_IT, NOT_LOOKED, "nothing looked at the screen"
        if "pc_click" in names and _CLICK_ASKED.search(words) and (req is None or not req.acted() and not req.stopped and not req.over):
            return _CLICK_IT, NOT_CLICKED, "nothing was clicked"
        said = sentence or f"{convo.model_text} {convo.held_text}".strip()
        # WHY not an honest "I could not": only a sentence that sounds done is held. The other way is still tried after it
        if (req is not None and not getattr(req, "sent_on", False) and not req.admits(said) and not _CANNOT.search(said)
                and self._may_send_on(convo, said) and _not_done(req, words or req.words)):
            return _ACT, NOT_DONE_EITHER, "the job is not done: only looked, or it failed"
        return None

    def _to_judge(self, convo) -> bool:
        """SOLVER on: a job that ran something and has not been looked at against its goals yet."""
        req = convo.request
        if not config.SOLVER or req is None or convo.relay is not None or req.judged:
            return False
        if convo.looking is req:
            return True
        words = self._asked_words(convo)
        # WHY acted: after a mere look-up Google may still be about to do the job, and two then worked it at once
        return bool(words and req.acted() and not convo.nudged and not convo.tools_active and not convo.outbox
                    and not _COMMANDS.search(words) and solver.is_job(words) and self._may_send_on(convo, ""))

    async def _judge(self, player, convo, say):
        """The one gate: Google's held words go out only when the look agrees with them. Else the loop's line, and only that."""
        req = convo.request
        if req is None:  # dropped while this was waiting to start
            convo.looking = None
            return
        say("(live: looking before anything is said)")
        try:
            line = await self._work_job(player, convo, self._asked_words(convo), say)
        finally:
            req.judged, convo.looking = True, None
        if req.stopped or convo.request is not req:
            return
        held = convo.held_text.strip()
        if line or not held:
            convo.held, convo.held_text, convo.held_since = [], "", None
            if line := line or req.outcome():
                self._have_said(convo, line)
            return
        req.agreed = True  # the rest of the same answer is still coming: it plays, it is not cut off
        over = convo.turn_done  # before the release: playing the held sound changes it
        convo.releasing = True
        self._release(player, convo, say)
        convo.releasing = False
        req.spoken.append(held)
        if over:  # else the end of the turn writes it down, once
            say(f"Jarvis: {held}")
            convo.model_text = ""

    def _release(self, player, convo, say):
        """Play the held answer, unless it repeats what this request was already told."""
        if self._to_judge(convo):
            if convo.looking is None:
                convo.looking = convo.request
                task = asyncio.get_running_loop().create_task(self._judge(player, convo, say))
                convo.checks.add(task)
                task.add_done_callback(convo.checks.discard)
            return
        held, text = convo.held, convo.held_text
        convo.held, convo.held_text, convo.held_since = [], "", None
        convo.pc_hold = False
        if not held and not text:
            return
        if convo.drop_audio or convo.local_handled:
            return
        if text and convo.relay is None and self._blind(convo):
            why = convo.camera.paused_reason
            say(f"(live: not saying {text.strip()[:60]!r}: no fresh camera picture)")
            convo.repeat, convo.camera_asked = True, False
            self._have_said(convo, f"I can't see the camera right now{': ' + why if why else ''}.")
            return
        owed = None if not text or convo.relay is not None or _PREAMBLE.match(text) or text.strip().endswith("?") else self._skipped(convo, text)
        if owed:
            say(f"(live: not saying {text.strip()[:60]!r}: {owed[2]})")
            convo.owed, convo.promise_due = owed, self.clock()
            return
        if text and claims_check.unlooked(convo.request, text):  # WHY: 31 December this slipped through and no log said why
            say(f"(live: 'not on the screen' goes unchecked: tools {convo.tools_active}, camera {convo.camera_asked}, "
                f"relay {convo.relay is not None}, pc {config.PC_CONTROL}, can read {'pc_read_screen' in self.tools})")
        if convo.request is not None and text and convo.request.already_said(text):
            say(f"(live: not saying that again: {text.strip()[:60]!r})")
            convo.repeat = True
            return
        if convo.request is not None and convo.request.false_claim(text):
            if not convo.nudged and (owed := self._try_another(convo, convo.request.problem())):
                say(f"(live: not saying {text.strip()[:60]!r}: {owed[2]})")
                convo.owed, convo.promise_due = (owed[0], convo.request.problem(), owed[2]), self.clock()
                return
            say(f"(live: not saying {text.strip()[:60]!r}: that is not what happened)")
            convo.repeat = True
            self._have_said(convo, convo.request.problem())
            return
        unproven = claims_check.unproven(convo.request, text, convo.user_text) if convo.relay is None else ""
        if unproven and self._block_claim(player, convo, say, unproven):
            return
        if unproven:
            say(f"(live: not saying {text.strip()[:60]!r}: nothing was run)")
            convo.repeat = True
            self._have_said(convo, claims_check.line(convo.request, unproven))
            return
        if convo.relay is None and checkpoint.person_help(text):
            say(f"(live: not saying {text.strip()[:60]!r}: that game is against a person)")
            convo.repeat = True
            convo.game_refused = True
            self._have_said(convo, checkpoint.NO_CHESS)
            return
        if convo.relay is None and checkpoint.unproven_verdict(convo.request, self._asked_words(convo) or convo.user_text, text):
            say(f"(live: not saying {text.strip()[:60]!r}: no engine result for that move)")
            convo.repeat = True
            if not self._ask_engine(convo, say):
                self._have_said(convo, checkpoint.NOT_CHECKED)
            return
        clean = self._speakable(convo, text)
        if text and clean.split() != text.split():
            say(f"(live: not saying {text.strip()[:60]!r} as it is)")
            if convo.relay is not None:  # he got our own line wrong: the local voice says it
                convo.relay.update(started=False, at=float("-inf"))
                convo.drop_audio = True
            elif clean:
                convo.repeat = bool(convo.request and convo.request.figures)  # the rest of a wrong answer is not played
                self._have_said(convo, clean)
            return
        if config.SOLVER and text and convo.relay is None and not (convo.request is not None and convo.request.calls) \
                and (owed := self._unproven_way(convo, text, unheard=True)):
            say(f"(live: not saying {text.strip()[:60]!r}: nothing has looked yet)")
            convo.owed, convo.promise_due = owed, self.clock()
            return
        convo.releasing = not (convo.screen_seen or (convo.request is not None and convo.request.apart))  # with positions known, later words are checked before they play too
        if convo.relay is None and not _PREAMBLE.match(text):
            convo.truth = None
        convo.model_text += text
        convo.answer.text = convo.model_text
        for data in held:
            self._play(data, player, convo, say)
        if self.captions is not None and text:
            convo.caption_queue.append((max(self.clock(), convo.last_chunk_start), convo.model_text))

    def _owes_answer(self, convo):
        """True while something you asked for has not been said yet: the line must not close."""
        req = convo.request
        waiting = (convo.truth or convo.relay or convo.held or convo.held_text or convo.gate.audio or convo.promise_due is not None
                   or convo.answering_here or convo.looking or (convo.turn_done and self._unanswered(convo)))
        return bool(waiting or (convo.answer_due is not None and req is not None and not req.stopped))

    def _catch_own_question(self, convo, say):
        """He asked you for permission himself instead of calling the tool that asks the real yes/no: that is not said, and he
        is prompted for the tool. Your spoken "yes" to his question would approve nothing."""
        text = f"{convo.model_text} {convo.held_text}".strip()
        req = convo.request
        words = convo.user_text.strip() or (req.words if req is not None else "") or convo.last_words
        if (convo.asked_himself or not text or convo.drop_audio or convo.local_handled or convo.tools_active or convo.outbox
                or (req is not None and (req.acted() or req.stopped or req.over)) or request.no_stands()
                or not (checkpoint.asks_permission(text) and checkpoint.wants_action(words))):
            return
        convo.asked_himself = True
        say(f"(live: not saying {text[:60]!r}: the tool asks for permission, not he)")
        convo.held, convo.held_text, convo.held_since, convo.answer_due = [], "", None, None

    def _unanswered(self, convo) -> bool:
        """Your words, and nothing heard or being worked on since."""
        words = convo.user_text.strip() or convo.last_words
        if convo.owed_since is None or len(words.split()) < 2 or stopflag.is_stop_phrase(words):
            return False
        return not (convo.tools_active or convo.outbox or convo.looking or convo.answering_here or convo.truth or convo.relay
                    or convo.held or convo.held_text or convo.waiting or convo.local_handled or convo.claimed
                    or convo.promise_due is not None or convo.answer_due is not None or convo.model_text.strip())

    def _no_answer_yet(self, convo, player, now) -> bool:
        """Never silence, whatever Google does or does not send."""
        return (self._unanswered(convo) and now - convo.owed_since >= 2 * self.no_answer_seconds
                and not player.busy() and not confirm.is_asking())

    def _may_send_on(self, convo, said) -> bool:
        """The limits on another try: never after a refusal or your "no", never a password or payment step, at most TRY_WAYS
        times and only within TRY_SECONDS."""
        req = convo.request
        return not (req is None or not req.calls or req.stopped or req.over or request.no_stands() or convo.tools_active or confirm.is_asking()
                    or req.tries >= config.TRY_WAYS or self.clock() - convo.job_started > config.TRY_SECONDS
                    # only your "no", a password or payment step and the safety refusals end a job; others say: another way
                    or any(res.of(r).status == res.REFUSED and res.of(r).reason in _ENDS_A_JOB for _n, r in req.results)
                    # WHY: something was pressed and no result seen; "nothing was done" would be wrong and invites a second press
                    or any(n in _PRESSES and res.of(r).reason == "no_change" for n, r in req.results)
                    or any(n == "open_app" and res.of(r).reason == "not_found" for n, r in req.results)  # there is no such app
                    or _ONLY_YOURS.search(said) or _ONLY_YOURS.search(req.words))

    def _try_another(self, convo, said):
        """(prompt, honest line, why) when the job is left undone and another way may be tried, else None."""
        req = convo.request
        if req is not None and getattr(req, "taken", False):
            return None
        if config.SOLVER and (owed := self._unproven_way(convo, said)):
            return owed
        if not self._may_send_on(convo, said):
            return None
        if (_HANDED_BACK.search(said) and not _HOW_TO.search(req.words)) or (_broke(req) and _CANNOT.search(said)):
            req.tries += 1
            if checkpoint.is_question(self._asked_words(convo)):
                req.look_only = True
                busy = any(res.of(r).status == res.FAILED and _GOOGLE_BUSY.search(str(r)) for _n, r in req.results)
                return _LOOK_AGAIN, BUSY_EYES if busy else NOT_SEEN_EITHER, "the question is not answered: looking once more"
            return _TRY, NOT_DONE_EITHER, "the job is not done: trying another way"
        if not getattr(req, "sent_on", False) and not said.strip().endswith("?") and _not_done(req, self._asked_words(convo)):
            return _ACT, NOT_DONE_EITHER, "the job is not done: only looked, or it failed"
        return None

    def _unproven_way(self, convo, said, unheard=False):
        """The solver's own cases: nothing is reported wrong, but no result shows what you asked for."""
        words = self._asked_words(convo)
        req = convo.request
        answered = req is not None and req.spoken and req.results and checkpoint.is_question(words) and res.of(req.results[-1][1]).status == res.OK
        if not words or convo.tools_active or _COMMANDS.search(words) or getattr(req, "taken", False) or getattr(req, "final", False) or answered:
            return None
        req = convo.request
        if req is None or not req.calls:  # nothing was tried: a question about the screen, answered without looking
            if not (unheard and checkpoint.is_question(words)  # heard already: the loop adds no second answer
                    and (checkpoint.asks_move(words) or _THE_SCREEN.search(words))):
                return None
        elif not (self._may_send_on(convo, said) and solver.not_proven(req, words, said, False)):
            if req.calls:  # so a real run says why the solver did not start
                print(f"(solver: not started for this turn: {'proven or nothing to check' if self._may_send_on(convo, said) else 'a limit, a refusal or a no'}, "
                      f"tools {[n for n, _r in req.results]})")
            return None
        return _SOLVE, NOT_DONE_EITHER, "not proven: working it on this PC"

    def _check_promise(self, convo):
        """A turn ended. Wait for the tool call when it was only "On it."; after the prompt, any end without one is the end."""
        req = convo.request
        if self._to_judge(convo):
            return  # the gate has it
        if not convo.nudged and convo.model_text.strip() and self._asked_words(convo):
            if owed := self._try_another(convo, convo.model_text):
                convo.owed, convo.promise_due = owed, self.clock() + TOOL_WAIT
                return
            if req is not None and req.calls and not convo.tools_active and _not_done(req, self._asked_words(convo)):
                print(f"(live: the job looks undone and is left: {req.tries} other ways tried, sent on {getattr(req, 'sent_on', False)}, "
                      f"{self.clock() - convo.job_started:.0f} s)")  # so a real run says which limit it was
        if (not convo.nudged and convo.user_text.strip() and _STILL_DOING.search(convo.model_text) and not convo.tools_active
                and not (req is not None and (req.stopped or req.over))):  # over: refused for safety, or by you
            convo.owed = (_FINISH_IT, NOT_FINISHED, "he said he was still doing it and stopped")
            convo.promise_due = self.clock() + TOOL_WAIT
            return
        if req is not None and (req.calls or req.stopped) or convo.tools_active:
            return
        if convo.nudged:
            convo.promise_due = self.clock()
        elif (convo.user_text.strip() and _PROMISE.search(convo.model_text) and _PREAMBLE.match(convo.model_text)):
            convo.promise_due = self.clock() + TOOL_WAIT

    async def _promise_overdue(self, convo, player, now, say):
        if convo.promise_due is None or now < convo.promise_due or player.busy() or convo.tools_active:
            return
        convo.promise_due = None
        asked, convo.asked_himself = convo.asked_himself, False
        owed = convo.owed
        # WHY last_words: the turn may be over by now, and "solve" was then sent to Google as if it were words
        words = self._asked_words(convo) or convo.last_words
        if config.SOLVER and owed and owed[0] in (_SOLVE, _TRY, _ACT, _LOOK_AGAIN, _CLICK_IT) and words:
            convo.owed, convo.nudged, convo.drop_audio, convo.answering_here = None, False, False, True
            say(f"(live: {owed[2]}: working it here)")
            task = asyncio.get_running_loop().create_task(self._solve_for_him(player, convo, words, say))
            convo.checks.add(task)
            task.add_done_callback(convo.checks.discard)
            return
        if owed and owed[0] == _LOOK_THROUGH:  # WHY not ask him to: on the PC he did not, and you were told to ask again
            convo.owed, convo.nudged, convo.drop_audio, convo.answering_here = None, False, False, True
            say(f"(live: {owed[2]}: looking now)")
            task = asyncio.get_running_loop().create_task(self._look_for_him(convo, say))
            convo.checks.add(task)
            task.add_done_callback(convo.checks.discard)
            return
        if not convo.nudged and not (asked and convo.prompted):
            convo.nudged = True
            if owed and owed[0] == _ACT and convo.request is not None:  # once, and it counts as one of the other ways
                convo.request.sent_on, convo.request.tries = True, convo.request.tries + 1
            convo.prompted = convo.prompted or asked
            say("(live: he asked for permission and called no tool: prompting once)" if asked else
                "(live: he said he was on it and called no tool: prompting once)" if not owed else
                f"(live: {owed[2]}: prompting once)")
            try:
                await convo.session.send_realtime_input(text=_CALL_IT if asked else owed[0] if owed else _NUDGE)
                convo.promise_due = self.clock() + self.no_answer_seconds
                return
            except Exception:
                pass
        convo.nudged = False
        convo.drop_audio = False
        convo.owed = None
        if config.SOLVER and (convo.model_text.strip() or convo.request is not None and convo.request.spoken):
            return  # one mouth: an answer has been given, no canned line is added after it
        if not self._ask_engine(convo, say):
            self._have_said(convo, owed[1] if owed else ONLY_ASKED if convo.prompted else DID_NOTHING)

    def _ask_engine(self, convo, say) -> bool:
        """You asked for a move and the engine was never asked: the PC asks it and says what it says."""
        req = convo.request
        if (not checkpoint.asks_move(self._asked_words(convo) or convo.last_words) or "stockfish" not in self.tools
                or req is not None and any(n == "stockfish" for n, _r in req.results)):
            return False
        convo.answering_here = True
        task = asyncio.get_running_loop().create_task(self._look_for_him(convo, say, "stockfish", {}))
        convo.checks.add(task)
        task.add_done_callback(convo.checks.discard)
        return True

    def _say_outcome(self, player, convo, say):
        """A tool gave a result and he said nothing about it: have it said, never leave you guessing."""
        if player.busy() or convo.tools_active or convo.held or confirm.is_asking():
            return
        convo.answer_due = None
        if getattr(convo.request, "taken", False):
            return
        if convo.request is not None and web_lookup.in_request(convo.request) is not None and not convo.request.spoken:
            convo.answering_here = True
            task = asyncio.get_running_loop().create_task(self._answer_here(convo, say))
            convo.checks.add(task)
            task.add_done_callback(convo.checks.discard)
            return
        if self._to_judge(convo):
            self._release(player, convo, say)  # it said nothing: the gate looks and speaks
            return
        if config.SOLVER and convo.request is not None and self._asked_words(convo) and not convo.nudged:
            # Google ran a tool and said nothing: the turn-end check never sees it, so the solver is offered it here
            if (owed := self._try_another(convo, "")) and owed[0] in (_SOLVE, _TRY, _ACT, _LOOK_AGAIN, _CLICK_IT):
                convo.owed, convo.promise_due = owed, self.clock()
                return
        line = convo.request.outcome() if convo.request is not None else ""
        if not line or convo.request.already_said(line):
            return
        say(f"(live: no answer from Google, having the result said: {line})")
        self._have_said(convo, line)

    async def _look_for_him(self, convo, say, name="camera_look", args=None):
        """He answered about the camera without looking: look now and have him say what is there."""
        began = self.clock()
        req = convo.request if convo.request is not None else self._request_for_call(convo)
        args = {"question": convo.user_text.strip()} if args is None else args
        try:
            result = res.of(await asyncio.to_thread(self._run_tool, name, args, req))
        finally:
            convo.answering_here = False
        req.calls.append((name, args, str(result), False))
        req.results.append((name, result))
        request.log_call(name, args, str(result.status), res.bad(result))  # a tool the PC ran itself is in the log too
        convo.camera_asked = False
        if not req.stopped and (convo.last_user_text_at or 0) <= began:  # no new words from you: Google ending its turn is not that
            self._have_said(convo, str(result) if result.status == res.OK and name == "camera_look" else result._say or NOT_SEEN)

    async def _solve_for_him(self, player, convo, words, say):
        """The fast way failed or was not proven: one loop works the job with the same tools and their yes/no."""
        req = convo.request if convo.request is not None else self._request_for_call(convo)
        line = await self._work_job(player, convo, words, say)
        req = convo.request or req
        req.judged = True
        if line and not req.stopped and convo.request is req:
            self._have_said(convo, line)

    async def _work_job(self, player, convo, words, say) -> str:
        """The loop itself: its one line, "" when there is nothing to add."""
        # WHY first: a tool of Google's that is still running changes the screen. Looking beside it, the loop opened the channel
        # again over the video that tool had just put on (2 January)
        until = time.monotonic() + config.SOLVER_SECONDS
        while convo.tools_active and not stopflag.is_stopped() and time.monotonic() < until:
            await asyncio.sleep(0.05)
        req = convo.request if convo.request is not None else self._request_for_call(convo)
        req.sent_on, req.tries, req.final = True, req.tries + 1, True  # one request, one try; Google says nothing more about it
        req.taken = True

        def run(name, args):
            result = res.of(self._run_tool(name, args, req))
            req.record(name, args, result)
            return result

        def look(window):
            from .tools import pc
            return pc.look_named(window)

        job = solver.Job(req, words, run, look, gone_quiet=lambda: convo.request is not req)
        work = asyncio.get_running_loop().create_task(asyncio.to_thread(job.solve))
        try:
            done, _pending = await asyncio.wait({work}, timeout=config.SOLVER_ACK)
            if not done:
                self._say_on_it(convo, player, say)
            line = await work
        finally:
            convo.answering_here = False
        if req.stopped or convo.request is not req:
            return ""
        if not line and not req.spoken:  # every request ends with one spoken line
            line = req.outcome() or "Done."
        return line

    async def _answer_here(self, convo, say):
        """Google read a page's text and said nothing: it is not asked again. Ollama answers from the same text, or the best
        matching sentence is read out. Google is not shut out while this is written: whichever answers first is heard."""
        req, turn, heard = convo.request, convo.turn_no, len(convo.answer.audio)
        try:
            line = await asyncio.to_thread(web_lookup.local_answer, req.words, web_lookup.in_request(req))
        finally:
            convo.answering_here = False
        if req.stopped or req.spoken or convo.held or convo.turn_no != turn or len(convo.answer.audio) > heard or player_busy(self._player):
            return
        req.final = True  # whatever arrives from Google about it now is dropped
        say(f"(live: no answer from Google, answering from the page here)\nJarvis: {line}")
        req.spoken.append(line)
        await asyncio.to_thread(self.say_local, line)

    def _have_said(self, convo, line, recorded=False):
        """Queue a line for Gemini to say. `recorded`: it is already in the log and history."""
        if convo.request is not None and convo.request.already_said(line):
            print(f"(live: not saying that twice: {line[:60]!r})")
            return
        convo.truth, convo.truth_at, convo.truth_recorded = line, self.clock(), recorded
        if convo.request is not None:
            convo.request.final = True  # one gate: this is its answer, no second version or doubt follows

    async def _relay_due(self, types, convo, player, now, say):
        """Hand a waiting line to Gemini, in his normal voice. The local voice only when the line is down or he stays silent."""
        reads = self.one_voice and self._reader is not None  # a line of its own: nothing to wait for
        if convo.truth and not convo.tools_active and not player.busy() and (reads or convo.turn_done or now - convo.truth_at >= RELAY_WAIT):
            line, convo.truth, convo.owed_since = convo.truth, None, None
            if reads:
                if convo.request is not None:
                    convo.request.spoken.append(line)
                    convo.request.final = True
                if not convo.truth_recorded:
                    say(f"Jarvis: {line}")
                self._queue_line(convo, line, say)
                return
            convo.local_handled, convo.local_due, convo.drop_audio = False, None, False
            convo.relay = {"line": line, "at": now, "started": False, "recorded": convo.truth_recorded}
            try:
                if convo.lost or convo.reconnect:
                    raise ConnectionError("the line is down")
                await convo.session.send_realtime_input(text=_RELAY.format(line=line.replace('"', "'")))
            except Exception:
                await self._local_instead(convo, say)
        elif convo.relay and not convo.relay["started"] and now - convo.relay["at"] >= RELAY_WAIT:
            await self._local_instead(convo, say)

    async def _local_instead(self, convo, say):
        relay, convo.relay = convo.relay, None
        convo.told = relay["line"]
        if convo.request is not None:
            convo.request.spoken.append(relay["line"])
            convo.request.final = True  # whatever Gemini sends about it later is dropped
        say(f"(live: Google did not say it, so the local voice does: {relay['line']})")
        await asyncio.to_thread(self.say_local, relay["line"])

    def _end_request(self, convo):
        """Stop ends all of it: the permission, the held answer and the wait for an answer."""
        if convo.request is not None:
            convo.request.stop()
        convo.held, convo.held_text, convo.held_since, convo.answer_due, convo.truth, convo.relay = [], "", None, None, None, None
        convo.promise_due, convo.nudged, convo.owed_since = None, False, None
        convo.owed = None

    def _request_for_call(self, convo):
        req = convo.request
        if req is None or req.stopped:
            trace.finish(req, "live")
            req = convo.request = Request(convo.user_text.strip() or convo.last_words)
            req.model = self.model or ""
            req.had = {title for _h, title in winfocus.windows()}  # what was open before: typing goes into what this opens
            req.strict = True
            confirm.new_request_reset()
            if request.only_go_ahead(req.words):
                words, at = self._asked
                req.before = words if self.clock() - at < request.AGAIN_SECONDS else ""
            else:
                self._asked = (req.words, self.clock())
            convo.acting, convo.acked, convo.ack_bytes, convo.releasing, convo.repeat = set(), False, 0, False, False
            convo.answered = False
            convo.job_started = convo.last_user_text_at or self.clock()
        if convo.answer.started is not None or req.spoken or convo.acked_clip:
            convo.acked = True  # he has already said "On it."
        convo.held, convo.held_text, convo.held_since = [], "", None  # another action: what was held was not the final answer
        convo.releasing = convo.repeat = False
        req.final, convo.truth, convo.relay = False, None, None
        convo.cut_claim = convo.ask_plain = False
        convo.plain_due = None
        convo.promise_due, convo.nudged = None, False
        convo.owed = None
        convo.answer_due = None
        return req

    # --- the conversation itself ---
    def _ask_ending(self, convo, say):
        """After each of your sentences: are you ending the conversation? The answer decides, not whether the Live model
        happened to call a tool. When nobody can be asked, what the model did stands."""
        words = convo.user_text.strip()
        req = convo.request
        if (self.judge is None or not words or convo.local_handled or convo.claimed or (req is not None and req.acted())
                or stopflag.is_stop_phrase(words)):
            return
        turn = convo.turn_no
        history = [pair for you, him in list(self._history)[-2:] for pair in (("user", you), ("model", him))]
        sentence = checkpoint.last_sentence(words)  # judged on its own, the ones before it are context
        if checkpoint.is_question(sentence) and not closing_words(words):
            return
        if sentence != words:
            history.append(("user", words[:-len(sentence)].strip() if words.endswith(sentence) else words))
        convo.judging = True

        async def run():
            try:
                ending = await asyncio.to_thread(self.judge, sentence, history)
            except Exception as err:
                say(f"(live: could not ask whether you are done: {describe(err)})")
                ending = None
            finally:
                convo.judging = False
            # WHY: the side check alone once hung up on a complaint. When only it says "ending", it is asked again, strictly.
            if ending and not convo.ending and self.sure is not None and not closing_words(words):
                try:
                    ending = await asyncio.to_thread(self.sure, sentence, history) is True
                except Exception as err:
                    say(f"(live: could not make sure you are done: {describe(err)})")
                    ending = False
                if not ending:
                    say(f"[live] not clearly a goodbye, the conversation stays open: {words[:120]!r}")
            if ending is None and plain_goodbye(sentence):
                ending = True
            # WHY: the model's "end" alone is a guess. Nobody to ask and no goodbye word in it: stay open for the usual wait.
            if ending is None and convo.ending and convo.control_turn == turn and convo.turn_no == turn + 1 \
                    and not convo.user_text.strip() and not (closing_words(words) or _BYE_WORD.search(words) or checkpoint.asks_to_end(words)):
                say(f"[live] not clearly a goodbye, the conversation stays open: {words[:120]!r}")
                convo.ending, convo.deadline, convo.quiet_since = False, None, None
                return
            if ending is None or convo.turn_no != turn + 1 or convo.user_text.strip():
                return  # you have said something since
            if ending and convo.job_said[1] == words:
                return  # it was a job ("you can shut the calculator now"), and he is doing it: not a goodbye
            if ending and not convo.ending and not convo.window:
                say(f"[live] ending, because you said: {words[:120]!r}")
                convo.ending, convo.ending_at, convo.control_turn = True, self.clock(), turn
                conversation.log(words, "end")
            elif not ending and convo.ending and not convo.stray and convo.control_turn == turn:
                say(f"[live] not a goodbye, the conversation stays open: {words[:120]!r}")
                convo.ending = False
                convo.deadline, convo.quiet_since = None, None
                conversation.log(words, "keep talking")
        task = asyncio.get_running_loop().create_task(run())
        convo.checks.add(task)
        task.add_done_callback(convo.checks.discard)

    def _may_end(self, convo):
        if not convo.user_text.strip() and self._just_said(convo):
            return True
        if closing_words(convo.user_text):  # WHY: he chose "end"; with the side check refused (429) nothing else can agree
            return True
        if checkpoint.is_question(checkpoint.last_sentence(convo.user_text.strip() or convo.last_words)):
            return False  # a question is never a goodbye
        turn, said = convo.job_said
        return not convo.local_handled and conversation.may_end(convo.user_text, said if turn == convo.turn_no else None)

    def _just_said(self, convo) -> str:
        """The words of the turn that has just been finished, when it was only talk: else ""."""
        words, at, turn = convo.finished
        return words if turn == convo.turn_no - 1 and self.clock() - at < LATE_END_SECONDS else ""

    def _control(self, convo, args, say):
        action = str(args.get("action", "")).strip().lower()
        try:
            seconds = float(args.get("seconds") or 0)
        except (TypeError, ValueError):
            seconds = 0.0
        spoken = bool(convo.model_text.strip())
        if action not in conversation.ACTIONS:
            return f"Unknown action. Use one of: {', '.join(conversation.ACTIONS)}."
        if action == "not_for_me":
            if convo.tools_active or convo.outbox or self._owes_answer(convo):
                return "Noted. Say nothing about what you just heard."  # what you did ask for is still owed
            # WHY ending, not a timer: a video woke him and every sentence of it was answered for 90 s (30 December).
            # Words of yours that follow open the line again, exactly as after a goodbye.
            convo.stray = convo.ending = convo.drop_audio = True
            convo.owed_since = None
            convo.ending_at, convo.control_turn = self.clock(), convo.turn_no
            convo.held, convo.held_text, convo.held_since = [], "", None
            conversation.log(convo.user_text.strip() or convo.last_words, "not for me")
            say("[live] not said to me: staying quiet")
            return "Say nothing at all."
        if action == "end":
            words = convo.user_text.strip() or convo.last_words
            if not self._may_end(convo):
                convo.end_asked = convo.turn_no  # your words may still be arriving: looked at again when the turn ends
                say(f"[live] end refused, not a goodbye: {words[:120]!r}")
                conversation.log(words, "end refused", self._window(convo))
                return ("NOT ENDED: the user has not said goodbye. A finished job is never a reason to end. Say nothing about this: "
                        "answer what they asked, and say nothing more if you already have.")
            say(f"[live] ending, because you said: {words[:120]!r}")
        # WHY one back for a late "end": your next words, and the "not a goodbye" check, both belong to the turn that was finished
        late = action == "end" and not convo.user_text.strip() and bool(self._just_said(convo))
        convo.decision, convo.control_turn = action, convo.turn_no - late
        if config.SOLVER:  # one mouth: held words and a turn just finished count as spoken, so no second goodbye
            spoken = spoken or bool(convo.held_text.strip()) or late
        if action == "end" and convo.ending and convo.bye_heard:  # the goodbye has been said: not a second one
            convo.bye_said = convo.drop_audio = True
            return "Done. The goodbye has been said: say nothing more."
        if action == "end":
            convo.ending, convo.ending_at = True, self.clock()
            reply = "Say ONE short goodbye, worded differently from earlier ones, and nothing else."
        elif action == "shorter_answers":
            convo.shorter = True
            reply = "From now on answer in one short sentence. Confirm in a few words."
        else:
            usual = 60 if action == "hold" else conversation.AFTER_TALK
            convo.window = max(5.0, min(seconds or usual, 180.0))
            reply = "Noted. Say nothing about it beyond what you are already saying."
        if action != "end":
            convo.owed_since = None  # you asked for quiet: nothing is owed
        say(f"[live] conversation: {action}{f' ({convo.window:.0f} s)' if convo.window else ''}")
        owed = action == "end" and (convo.tools_active or convo.outbox or self._owes_answer(convo))
        if config.SOLVER and action == "end" and spoken and not (convo.tools_active or convo.outbox):
            reply = "Done. You have already spoken: say nothing more."  # what is held still goes out, once
            convo.bye_said = True  # and whatever Google still writes after it is not played
        elif spoken and not owed:  # he has already answered in this turn: nothing is said twice
            convo.drop_audio = True
            reply = "Done. You have already spoken: say nothing more."
        elif action == "end" and not owed:
            convo.bye_due = True
        return reply

    def _replace_job(self, convo, say):
        """Drop the running job when your newest words ask for something else."""
        job = convo.job
        if (job is None or (convo.last_user_text_at or 0) - job.started <= 1.5 or convo.user_text.strip() in job.words
                or not conversation.new_request(convo.user_text)):
            return
        self._cancel_job(job, say)
        convo.job = None

    def _cancel_job(self, job, say):
        say(f"(live: dropping the earlier job for your newer request)")
        job.replaced = True
        job.cancel.set()
        job.req.stop()
        stopflag.supersede("a newer request")

    async def _on_tool_call(self, session, types, call, convo):
        control = [fc for fc in call.function_calls if fc.name == conversation.NAME]
        if control:
            await (convo.session or session).send_tool_response(function_responses=[
                types.FunctionResponse(name=fc.name, id=fc.id, response={"result": self._control(convo, dict(fc.args or {}), print)})
                for fc in control])
            others = [fc for fc in call.function_calls if fc.name != conversation.NAME]
            if not others:
                return
            call = SimpleNamespace(function_calls=others)
        if getattr(req := convo.request, "taken", False) and not req.stopped:  # one owner: the PC has it, nothing runs twice
            await (convo.session or session).send_tool_response(function_responses=[
                types.FunctionResponse(name=fc.name, id=fc.id, response={"result": "This PC is doing it itself. Call no tool and say nothing."})
                for fc in call.function_calls])
            return
        convo.bye_due = convo.bye_said = convo.bye_heard = False
        convo.job_said = (convo.turn_no, convo.user_text.strip())
        convo.finished = ("", 0.0, -1)  # he is working now: earlier words are no goodbye
        if self._turn is not None:
            self._turn["trips"] += 1
            self._turn["tools"] += [fc.name for fc in call.function_calls]
        if self._player is not None:
            self._ack(convo, self._player, call.function_calls, print)
        if convo.stage is not None and convo.stage["call"] is None:
            convo.stage.update(call=self.clock(), tool=call.function_calls[0].name)
        if await self._local_first(convo, self._player, call.function_calls, print):
            await (convo.session or session).send_tool_response(function_responses=[
                types.FunctionResponse(name=fc.name, id=fc.id, response={"result": ALREADY_DONE}) for fc in call.function_calls])
            return
        convo.tools_active += 1
        convo.tool_running = True
        pc = any(is_pc_tool(fc.name) for fc in call.function_calls)
        convo.pc_running = convo.pc_running or pc
        convo.deadline = None
        generation = convo.generation
        sent_job = False
        try:
            if any(fc.name not in request.LOOKS for fc in call.function_calls):
                self._replace_job(convo, print)
            req = self._request_for_call(convo)
            if not req.calls and self.transcribe is not None and any(fc.name not in REPEATABLE for fc in call.function_calls):
                threading.Thread(target=self._check_hearing, args=(req,), daemon=True, name="second-hearing").start()
            convo.acting |= {fc.name for fc in call.function_calls}
            if convo.camera is not None and any(fc.name == "camera_look" for fc in call.function_calls):
                threading.Thread(target=lambda: camera.status()["on"] and convo.camera.asked(), daemon=True, name="camera-follow").start()
            convo.screen_seen = convo.screen_seen or any(fc.name.startswith("pc_") for fc in call.function_calls)
            self._clear_stop_if_new_instruction(convo)  # a new instruction said after a stop lets this call through
            for asked in call.function_calls:
                fc = self._route(req, asked)
                job = None
                key = (fc.name, json.dumps(dict(fc.args or {}), sort_keys=True, default=str))
                if fc.name not in REPEATABLE and (convo.block_all or key in convo.blocked):
                    print(f"(live: not running {fc.name} again after the reconnect)")
                    result = res.unconfirmed(ALREADY_RUN, "already_run", say="That may already be done, so please check.")
                elif fc.name == "web_task_done":
                    result = "web_task has already done this whole job. Say its result once."
                elif (result := req.gave_up(fc.name, dict(fc.args or {}))) is None:
                    if fc.name == "web_task":  # one job at a time
                        for old in (convo.job, self._job):
                            if old is not None and old.req is not req and not old.replaced:
                                self._cancel_job(old, print)
                        job = convo.job = self._job = _Job(req, req.words, self.clock())
                    if fc.name in REPEATABLE:
                        result = await self._run_one(fc, req)
                    else:
                        async with convo.action_lock:
                            if (ended := req.gave_up(fc.name, dict(fc.args or {}))) is not None:  # refused while this one waited its turn
                                result = ended
                            else:
                                convo.actions.append((self.clock(), *key))
                                convo.turn_actions += 1
                                result = await (self._run_one(fc, req) if job is None else self._run_one(fc, req, job))
                    if job is not None and job.replaced:
                        result = "CANCELLED: the user asked for something else. Say nothing about this job, now or later."
                        sent_job = True
                    else:
                        req.record(fc.name, dict(fc.args or {}), result)
                    if job is not None and convo.job is job:
                        convo.job = None
                convo.outbox.append(types.FunctionResponse(name=asked.name, id=asked.id, response={"result": identity.show(result) if isinstance(result, str) else result}))
        finally:
            convo.tools_active -= 1
            if self._turn is not None:
                self._turn["tool_done"] = self.clock()
            if pc:
                convo.pc_last_end = self.clock()
            if convo.tools_active <= 0:
                convo.pc_running = False
            self._last_audio_end = self.clock()  # the yes/no question is still ringing in the room: wait before listening again
            convo.tool_running = convo.tools_active > 0
            convo.last_tool_end = self.clock()
        await asyncio.sleep(BATCH_SETTLE)
        if convo.tools_active or not convo.outbox:
            return  # another call of this request is still running: its task hands everything back
        responses, convo.outbox = convo.outbox, []
        req.handed_back = True
        if convo.stage is not None:
            convo.stage["done"] = self.clock()
        if sent_job and req.stopped:  # a dropped job never speaks: not even about being dropped
            convo.drop_audio = convo.drop_audio or not convo.user_text.strip()
        if convo.generation != generation and convo.handle is None:
            return  # a fresh session never asked for this: it has the recap instead
        try:
            await (convo.session or session).send_tool_response(function_responses=responses)
        except Exception as err:  # the sender or receiver notices a dead line and replaces it
            print(f"(live: could not hand the tool result back: {describe(err)})")
        if any(name not in REPEATABLE for name in convo.acting):
            convo.answered = True
        if config.SOLVER and not req.stopped and (line := _one_proven_step(req)):
            # WHY at once: Google took 4-9 s to say what the tool had already proven, and the solver looked again before that
            req.judged = True
            print(f"(live: one step, proven: said at once: {line})")
            self._have_said(convo, line)
        elif not req.stopped:
            page = web_lookup.in_request(req) is not None  # its text is here: after this the PC starts on the answer too, and the first one is heard
            convo.answer_due = self.clock() + min(self.no_answer_seconds, 2.0 if page else self.no_answer_seconds)  # every tool result is owed one spoken answer, reads too

    def _route(self, req, fc):
        """A several-step web job asked for with a single tool goes to web_task, in your own words."""
        steps = ("web_open", "web_click", "web_type", "web_press", "web_look", "open_website")
        if (again := web_agent.corrected_job(req.words, [you for you, _him in self._history])) is not None:
            req.words = again  # "No, I wanted...": the first website job again, with what you added
        if (fc.name in (*steps, "web_task", "web_search") and "web_lookup" in self.tools and features.on("agent")
                and (found := web_lookup.lookup_job(req.words))):  # only reading: one plain lookup, no agent
            if any(name == "web_lookup" for name, _result in req.results):
                if fc.name in ("web_search", "web_open"):
                    return fc  # the page did not hold the answer: he may search on (the one rule for questions)
                return SimpleNamespace(name="web_task_done", args={}, id=fc.id)
            print(f"(live: only a lookup: web_lookup instead of {fc.name})")
            return SimpleNamespace(name="web_lookup", args={"site": found[0], "search": found[1], "question": req.words}, id=fc.id)
        by_hand = ("pc_steps", "pc_click", "pc_type", "pc_press", "pc_scroll", "pc_use", "pc_look")  # not for a website job: they go by mouse position
        if any(name == "web_task" and res.of(result).reason == "no_model" for name, result in req.results) and fc.name.startswith("web_"):
            return fc  # the agent has no model to think with: the job goes on by element name in the same window
        if fc.name == "pc_steps":
            print(f"(live: pc_steps as asked, for {req.words!r})")
        if (fc.name in (*steps, *by_hand) and "web_task" in self.tools and features.on("agent") and web_agent.web_job(req.words)
                and not browser_guard.for_your_eyes(req.words)):  # to play or show: in your own browser, never his own window
            if ran := [result for name, result in req.results if name == "web_task"]:
                if res.bad(ran[-1]):  # it did not do the job: the other way must not be swallowed as "already done"
                    return fc
                return SimpleNamespace(name="web_task_done", args={}, id=fc.id)
            print(f"(live: a job of several steps: web_task instead of {fc.name})")
            return SimpleNamespace(name="web_task", args={"task": req.words}, id=fc.id)
        return fc

    def _check_hearing(self, req):
        """Local Whisper's ears, run beside the tool (never delaying it): when the two differ strongly, its words are kept."""
        try:
            other = (self._local_hearing() or "").strip()
        except Exception as err:
            print(f"(second hearing check failed: {err})")
            return
        if other and req.words and confirm.disagree(req.words, other):
            print(f"(live: Google heard {req.words!r}, this PC heard {other!r})")
            if not req.words.isascii() and other.isascii():  # Google wrote another language than was spoken
                req.words = other

    async def _in_your_alphabet(self, text, convo, say) -> str:
        """Google wrote another alphabet (2 January: Japanese for English): this PC's own words are used, once."""
        if self.clock() - convo.own_words_at < 5.0:
            return ""  # a later piece of the same sentence: this PC's words already hold all of it
        try:
            mine = (await asyncio.to_thread(self._local_hearing) or "").strip()
        except Exception as err:
            print(f"(second hearing check failed: {err})")
            return text
        if not mine or _foreign(mine):
            return text
        say(f"(live: Google wrote {text.strip()!r}, this PC heard {mine!r}: using what this PC heard)")
        convo.own_words_at = self.clock()
        return mine

    async def _run_one(self, fc, req, job=None):
        """Run one tool call in a thread, but stop WAITING for it the moment a stop is requested: the answer goes back to
        Gemini at once (queued calls after it are never started). The thread itself ends at its next PC action."""
        if (stopped := stopflag.refusal(sleep=lambda s: None)) is not None:
            return stopped  # queued call, stop came first: never started
        loop = asyncio.get_running_loop()
        task = loop.create_future()
        given_up = job.cancel if job is not None else threading.Event()

        def work():  # our own daemon thread (not to_thread): a stuck tool must never keep asyncio.run, or the program, from ending
            confirm.give_up_on(given_up)
            try:
                result = self._run_tool(fc.name, dict(fc.args or {}), req)
            except BaseException as err:  # _run_tool catches everything itself; this is the last safety net
                result = res.failed(f"{fc.name} failed: {err}", "error", say="That did not work.")
            if job is not None and job.detached and not job.replaced:
                line = res.of(result).say
                if self.announce(line) is None:  # no conversation now: the local voice
                    self.say_local(line)
            try:
                loop.call_soon_threadsafe(lambda: task.done() or task.set_result(result))
            except RuntimeError:  # the conversation ended while this stopped task was still finishing: nobody is waiting
                pass
        threading.Thread(target=work, daemon=True, name=f"live-tool-{fc.name}").start()
        began, warned = self.clock(), False
        seen = began
        limit = max(config.TOOL_GIVE_UP, getattr(self.tools.get(fc.name), "give_up_seconds", 0))  # a browser job takes minutes
        if fc.name == "web_lookup" or (fc.name == "web_task" and web_agent.is_lookup(req.words)):
            limit = config.AGENT_LOOKUP_SECONDS + 3  # the agent stops itself at the limit; this is the backstop
        while not task.done():
            await asyncio.wait({task}, timeout=0.02)
            now = self.clock()
            if confirm.is_asking():
                began += now - seen  # WHY: the time you take to answer is not the tool being stuck
            seen = now
            took = now - began
            if not warned and took > config.TOOL_STILL_WORKING:
                warned = True  # never go silent: after 5 s say so (local voice, in a thread: speaking takes time)
                self.soft_cue()  # one voice: a soft tick, not the local voice saying a sentence
            if job is not None and job.replaced:
                return res.refused("CANCELLED: the user asked for something else.", "cancelled", "")
            if took > limit:
                given_up.set()  # nobody waits for it now: it must not ask you, or act on an answer
                return res.unconfirmed(f"{fc.name} did not finish in {limit:g} seconds and I gave up. Tell the user in ONE sentence what you were "
                                       "doing and that it did not finish, and offer one fix (try again, or do it themselves). Do not claim it worked.",
                                       "timeout", say="That took too long, so I stopped waiting; it may not be finished.")
            if stopflag.is_stopped():
                return (f"STOPPED by the user ({stopflag.reason()}) while {fc.name} was running. Do nothing more on the PC. "
                        "Say you stopped and wait for the next instruction.")
        return task.result()

    def _was_it_you(self, name, args, req):
        """Before an action on words that may not be yours: one short yes/no. None = go ahead. Looking needs no question."""
        if req.sure or name in request.LOOKS or name in ("camera_look", "camera_watch", conversation.NAME):
            return None
        if not self._not_your_voice():  # only a voice your lock says is not yours; how much you said is no reason
            return None
        on = str(args.get("target") or args.get("window") or args.get("app_name") or args.get("url") or "")[:60]
        refused = confirm.permission(f"I am not sure that was meant for me. It would use {name.replace('_', ' ')}"
                                     f"{f' on {on}' if on else ''}.")
        req.sure = refused is None
        return refused

    def _not_your_voice(self) -> bool:
        """The voice lock, when you have enrolled, on what was just heard."""
        verifier, heard = speakerid.current(), list(self._recent)
        if verifier is None or not heard:
            return False
        try:
            verdict = verifier.check(np.frombuffer(b"".join(heard), dtype=np.int16).astype(np.float32) / 32768.0, "action")
        except Exception as err:
            print(f"(live: the voice could not be checked: {type(err).__name__})")
            return False
        return not verdict.ok and verdict.reason == "not_you"

    def _run_tool(self, name, args, req):
        fn = self.tools.get(name) or self.tools.get(re.sub(r"(?<=[a-z])(?=[A-Z])", "_", name).lower())  # "pc_waitFor"
        if fn is None:
            return res.failed(f"There is no tool called {name}.", "no_tool", say="I cannot do that.")
        if name not in request.LOOKS and name != conversation.NAME and _only_my_name(req.words):
            req.final = True
            return res.refused("Nothing was done: that was only your name, so the user is calling you. Say nothing and wait.", "only_look", "")
        if why := self._question_only(name, req):
            return why
        if name in NAMED_TOOLS:
            args = self._heard_name(NAMED_TOOLS[name], args, req)
        intent.set_user_text(req.words)  # thread-local, so it is set here, in the thread that runs the tool
        confirm.set_second_opinion(self._local_hearing)  # only asked for if the tool asks a yes/no
        stopflag.begin_task()  # a newer instruction ("do this instead") cancels this thread at its next action
        step, ok = hud.step_start(name, request.safe_args(args)), False
        try:
            with req.tool():  # the permission to ask you lasts exactly as long as this tool runs
                if (refused := self._was_it_you(name, args, req)) is not None:
                    return refused
                value = res.of(fn(**args))  # @destructive tools ask yes/no inside the function: Gemini can't skip it
            ok = None if value.status == res.UNCONFIRMED else not res.bad(value)
            return value
        except TypeError as err:
            return res.failed(f"Wrong arguments for {name}: {err}", "bad_arguments")
        except Exception as err:
            return res.failed(f"{name} failed: {err}", "error", say="That did not work.")
        finally:
            hud.step_end(step, ok)
            intent.set_user_text(None)
            confirm.set_second_opinion(None)

    def _question_only(self, name, req):
        """A question never acts when it is tried again, and never while a game is in front."""
        if name in request.LOOKS or name == "camera_look":
            return None
        if getattr(req, "look_only", False):
            return res.refused("Nothing was done: the user asked a question, so only look. Answer them now.", "only_look", "")
        if name in _OPENS and games.input_refusal() and checkpoint.is_question(req.words):
            return res.refused(f"Nothing was done: {games.REFUSAL}. The user asked a question: only look, then answer.", "game", "")
        return None

    def _heard_name(self, key, args, req):
        """The model decided from Google's ears. Before anything is opened by name, this PC's ears have the last word on it."""
        if self.transcribe is None or not args.get(key):
            return args
        try:
            mine = self._local_hearing()
        except Exception as err:
            print(f"(second hearing check failed: {err})")
            return args
        fixed = heardnames.correct(str(args[key]), mine, app_name=True)
        if fixed == str(args[key]):
            return args
        print(f"(live: Google heard {args[key]!r}, this PC heard {mine!r}: opening {fixed!r})")
        req.words = heardnames.correct(req.words, mine)
        return {**args, key: fixed}

    def _local_hearing(self):
        """Local Whisper's version of your latest words (from the same microphone audio Gemini got)."""
        if self.transcribe is None or not self._recent:
            return None
        asked = time.monotonic()
        with self._hearing_lock:  # WHY one at a time: three tools asking at once took Whisper over 25 s on a CPU
            done, text = self._heard_locally
            if done > asked:
                return text  # finished while this caller waited: the same words
            audio = np.frombuffer(b"".join(list(self._recent)), dtype=np.int16).astype(np.float32) / 32768.0
            text = self.transcribe(audio)
            self._heard_locally = (time.monotonic(), text)
            return text


def _speaking_time(text):
    return len(text.split()) / 2.5  # about how long he takes to say it: the subtitles stay that long


class LiveVoiceLoop(VoiceLoop):
    """The normal wake loop, except that after "hey jarvis" Gemini Live handles the whole conversation when it can."""

    def __init__(self, *args, live=None, mic=None, **kw):
        super().__init__(*args, **kw)
        self.live, self.mic = live, mic

    def _tell_offline(self):
        """Live lost the internet: queue the notice for after the next answer."""
        if getattr(self.live, "lost_internet", False) is True and hasattr(self.brain, "go_offline"):
            self.brain.go_offline()

    def _live_was_here(self):
        """The brain on this PC must know what was just said in Live."""
        take_over = getattr(self.brain, "take_over", None)
        if take_over:
            take_over()

    def _record_and_answer(self):
        """Every turn goes to Live when Google is there, also in the middle of a chat this PC had to take over: same voice again."""
        if self.state not in (State.LISTENING, State.FOLLOWUP) or self.live is None or not self.live.available():
            if self.live is not None:
                getattr(self.live, "_said_meanwhile", list)()  # not going to Google after all: stop keeping the sound
            return self._answer_here()
        was, prefix = self.state, list(self.prefix or [])
        self.prefix = None
        self._enter(State.THINKING, "live conversation")
        try:
            self.live.converse(self.mic, prefix, say=print)
        except LiveUnavailable as err:
            print(f"(live ears unavailable, using the Whisper path: {err})")
            getattr(self.live, "_said_meanwhile", list)()
            self._tell_offline()  # main.reply says it after the answer
            self.prefix = list(self.live.unanswered) or prefix or None  # the line may have died after you started talking
            self._enter(was, "live unavailable")
            return self._answer_here()
        self._live_was_here()
        if self.live.dropped is not True:
            return self._enter(State.IDLE, "live conversation ended")
        # the line is gone, the conversation is not: no wake word needed
        self.live.carry_on = time.monotonic()
        self._tell_offline()
        self.prefix = list(self.live.unanswered) or None
        if self.prefix:
            return self._enter(State.LISTENING, "Google dropped: answering here")
        if (note := self.brain.take_notice() if hasattr(self.brain, "take_notice") else None) and self.speaker:
            self.speaker.speak(note)
            self.speaker.wait()
        return self._enter(State.FOLLOWUP, "Google dropped: carrying on here")

    def _answer_here(self):
        super()._record_and_answer()
        if self.live is not None and self.state is not State.IDLE:
            self.live.carry_on = time.monotonic()  # Live may be back for the next turn: it must know this one
