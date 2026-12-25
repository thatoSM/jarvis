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
import functools
from collections import deque
import json
import queue
import re
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from . import chesspage, config, confirm, figures, gamemode, geminilog, intent, interruptlog, look, memory, mistakes, reader, sight, speakerid, status, stopflag, thinking, trace
from .talkover import TalkOver
from . import ack, checkpoint, chesstalk, connectivity, conversation, features, request, screenread, stages, turnlog
from . import claims as claims_check
from . import hearing, identity, muscle, names
from . import result as res
from .checkpoint import NO_ANSWER, _COORDS, _PLAN, _PREAMBLE, _TOOL_NAMES
from .request import Request, failed
from .gain import AutoGain
from .tool_schema import to_ollama_tool
from .browser import agent as web_agent
from .browser import lookup as web_lookup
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


# Tools that only read: running one twice changes nothing. Everything else is never run again after a dropped connection.
REPEATABLE = request.READS  # safe to run again after a dropped line
ALREADY_RUN = ("Not run again: this was already started before the connection dropped, so it may be done. "
               "Tell the user in one sentence and ask them to check.")
ACTION_MEMORY = 60.0  # seconds an action counts as "may just have happened" when the line is replaced
CONNECT_TIMEOUT = 10.0
CLEAR_SPEECH_PROB, CLEAR_SPEECH_SECONDS, PHRASE_END_SECONDS, PHRASE_MAX_SECONDS = 0.8, 0.5, 0.6, 10.0
SILENT_RECONNECTS = 2  # per conversation
ERROR_RECONNECTS = 3
BATCH_SETTLE = 0.12  # seconds to wait for more tool calls of the same request before handing the results back together
ACK_SECONDS = 1.6  # "On it." while the tools run: this much of his voice, once
ACK_AFTER = 1.5  # an answer not started this long after your words, with a job running: the saved "On it."
ACK_QUIET = 1.2  # you asked for a lookup and have been quiet this long: no need to wait for the tool call
# these always take longer than ACK_AFTER: "On it." as soon as they are called
SLOW_TOOLS = {"web_lookup", "web_task", "web_research", "web_play", "web_search", "wikipedia_lookup", "search_studystash", "pc_read_screen"}
# never "On it." for these, however long they take
QUICK_TOOLS = {"open_app", "open_website", "windows_search", "get_time", "set_timer", "list_timers", "cancel_timer", "system_action",
               "add_note", "list_notes", "search_notes", "remember_fact", "recall_facts", "offline_help", conversation.NAME,
               "tell_when_appears", "close_when_appears", "stop_watching_windows"}
# the one update for a long job, by what is running: recorded once in his voice, like "On it."
UPDATES = {"web_lookup": "Still reading the page", "web_research": "Still reading the pages", "web_search": "Still searching",
           "pc_read_screen": "Still reading the screen"}
UPDATE_OTHER = "Still working on it"
HOLD_MAX = 2.0  # seconds an answer after an action is held back, to see it is not a repeat or a step before another action
RELAY_WAIT = 3.0  # seconds Gemini has to start saying a line we hand it, before the local voice says it
FRAGMENT_WAIT = 3.0  # how long half an "On it." waits for its other half
# tools a local command can stand in for: only these wait a moment when Gemini calls them before your words have arrived
LOCAL_TOOLS = {"get_time", "open_app", "open_website", "pc_press", "pc_tabs", "pc_close_tab", "pc_type_window", "set_timer", "windows_search"}
WORDS_WAIT = 0.4  # seconds such a call waits for the transcript
QUIET_EARLY, TEXT_EARLY = 0.5, 0.25  # mic quiet this long and the transcript still this long: a command need not wait the full settle
STILL_TALKING = 0.3  # a voice this recent: you have not finished ("open YouTube ... and search cats")
ALREADY_DONE = "Already done by the PC. Say nothing."
SPEAKING_GRACE, SPEAKING_HOLD_MAX = 4.0, 20.0  # seconds of quiet before closing (you may pause to think); the most talk can delay it
PAUSE_HOLD_MAX = 2.0  # seconds his answer waits at most for you to go quiet (a TV must not hold it for ever)
_IGNORE = object()
IGNORE_HOLDS = 5.0  # seconds an ignored turn stays ignored if Google never ends it
CHECK_AFTER, CHECK_ANYWAY = 0.5, 3.0  # words are checked on this PC once they stop, or after this long if they do not
UNCONFIRMED_GRACE = 10.0  # extra seconds the line waits for a check that has not happened yet
_TURN_END = type("TurnEnd", (), {"interrupted": False, "input_transcription": None, "output_transcription": None,
                                 "model_turn": None, "generation_complete": False, "turn_complete": True})()
_RELAY = 'This is a message from the PC, not from the user. Say exactly this to the user in your normal voice, and nothing else: "{line}"'
# Google sometimes stops in the middle of a sentence. He is then told, once, to finish it.
_FINISH = ('This is a message from the PC, not from the user. Your last answer stopped half way, after: "{tail}". Say only the rest of '
           'that sentence, now, and nothing else. Do not start again and do not mention this message.')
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
HOLD_FAILED = 8.0  # longer after a failed action: the whole sentence is checked against what happened before it is played
TOOL_WAIT = 3.0  # "On it." and no tool call this long after: Gemini is prompted, once
_PROMISE = re.compile(r"\b(on it|one moment|just a (?:moment|second|sec))\b", re.I)
_NUDGE = ("This is a message from the PC, not from the user. You said you were on it but called no tool, so nothing has happened. "
          "Call the tool now for what the user asked. Do not say anything first.")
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
                "properties": {k: {"type": v["type"].upper(), "description": v["description"],
                                   **({"items": {"type": v["items"]["type"].upper()}} if "items" in v else {})} for k, v in props.items()},
                "required": spec["parameters"]["required"],
            }
        out.append(decl)
    return out


PC_TOOL_NAMES = {"open_app", "open_website"}  # plus everything that starts with pc_: these are "a PC task"


def is_pc_tool(name):
    return name.startswith("pc_") or name in PC_TOOL_NAMES


def _in_front() -> str:
    """The app and page in front when you woke him (the window's title only; never a password or bank page's)."""
    title = sight.foreground_title().strip()
    if not title or sight.is_sensitive(title) and not chesspage.chess_title(title):
        return ""
    return f"\nThe window in front when the user woke you: {chesspage.without_board(title)[:120]!r}. 'This', 'here' and 'the page' mean that."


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
    """Reads the shared mic on a thread and hands 16-bit PCM bytes to `on_chunk`. Frames are dropped while `muted()`:
    WHY: while he talks (or a tool waits for your yes/no) the mic would only hear his own voice."""

    def __init__(self, mic, muted=lambda: False, gain=True):
        self.mic, self.muted = mic, muted
        self.auto_gain = AutoGain(block_seconds=0.128) if gain else None  # your mic is quiet: lift it like the wake model does
        self.overheard = None  # (pcm, muted): every block, so this PC can hear a new chess move over his voice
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
        try:
            with self.mic.listen("int16") as stream:
                while not self._stop.is_set():
                    parts = [stream.read(512)[0].reshape(-1) for _ in range(4)]  # 4 x 32 ms = 128 ms per message
                    muted = self.muted()
                    block = np.concatenate(parts)
                    if self.overheard is not None:
                        loud = self.auto_gain.apply(block, learn=False) if self.auto_gain is not None else block
                        self.overheard(loud.astype(np.int16).tobytes(), muted)
                    if muted:
                        continue
                    if self.auto_gain is not None:
                        block = self.auto_gain.apply(block)
                    on_chunk(block.astype(np.int16).tobytes())
        except Exception as err:  # unplugged mic: the watchdog ends the conversation
            print(f"(live: microphone stopped: {err})")


class Player:
    """Plays 24 kHz PCM from Gemini. `busy()` is true while audio is queued or playing."""

    def __init__(self):
        import sounddevice as sd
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
                samples = np.frombuffer(pcm, dtype=np.int16)
                self.level = float(np.sqrt(np.mean((samples / 32768.0) ** 2))) if len(samples) else 0.0
                look.now.voice(samples, RECV_RATE)
                self._stream.write(pcm)
            except Exception:
                pass
            self._playing = False


# ---------- the conversation ----------
class _Convo:
    def __init__(self, clock):
        self.start = clock()
        self.user_text, self.model_text = "", ""
        self.cut_by_google = self.generated = self.finished_for_you = False
        self.request = None  # what you asked for: words, permission, tool calls, results, what was said (jarvis/request.py)
        self.acting = set()  # names of the tools called for it
        self.answered = False  # that request has had a finished turn or its results: your next words are a new one
        self.last_words = ""  # what you said in the exchange before this one ("On it." ends it while the tool is still running)
        self.outbox = []  # tool results waiting to be handed back together
        self.action_lock = asyncio.Lock()  # actions on the PC run one at a time, in the order asked
        self.ack_bytes = 0  # how much "On it." has been played while tools ran
        self.acked = False
        self.held, self.held_text, self.held_since = [], "", None  # an answer after an action, not played yet
        self.releasing = False  # the held answer was let through: the rest of it plays as it comes
        self.repeat = False  # this answer repeats one already given: drop the rest of it
        self.answer_due = None  # when to say the outcome ourselves if he says nothing
        self.silent_due = None  # your words got a finished turn with no sound at all: say so after this
        self.truth = None  # a line waiting to be handed to Gemini to say (e.g. what really happened)
        self.truth_at = None
        self.relay = None  # the line Gemini has been asked to say: {"line", "at", "started", "recorded"}
        self.truth_recorded = False  # the line is already in the log and history: saying it must not record it twice
        self.gate = _AckGate()  # half an "On it." waits here for its other half
        self.promise_due = None  # "On it." was said with no tool call: when to act on that
        self.nudged = False  # Gemini has been prompted for the missing tool call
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
        self.text_at_stop = 0  # len(user_text) when the stop came: what you say after it is the new instruction
        self.last_user_text_at = None
        self.first_audio_at = None
        self.exchanges = 0
        self.error = None
        self.done = False
        self.turn_done = False  # Google finished SENDING the answer (turn_complete); it may still be playing for many seconds
        self.quiet_since = None  # when playback really ended after that
        self.last_voice_at = float("-inf")  # last mic block that sounded like speech (seen locally, no transcript needed)
        self.held_for_speech = None  # since when talk has been keeping a line open that was due to close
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
        self.deciding = False  # the chess coach is on: this PC's own hearing is being asked too
        self.turn_waiting = False  # Google's turn ended while we were still deciding
        self.noisy = False  # the last words were noise to this PC: check the next ones too
        self.early = None  # (job, future): a learned job started before you finished talking
        self.redo = ""  # this PC's words for a sentence Google wrote in another language: sent to him instead
        self.lines = 0  # lines of ours waiting to be read or being read
        self.stage = None  # timings of the request in hand (jarvis/stages.py)
        self.local_answer = ""
        self.ignored = False  # this turn was not for him: no reply, no command, no tool, until Google ends it
        self.ignored_at = 0.0
        # the follow-up window counts from speech this PC's own ears confirmed (only when there are ears: self.transcribe)
        self.window_from = clock()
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
        self.end_asked = None  # turn in which the model asked to end before your words for it had arrived
        self.question_answered = False  # the last thing was a question and it has its answer: listen AFTER_JOB seconds
        self.answering_here = False  # this PC is writing the answer Google has not given yet
        self.why_closed = ""
        self.job = None  # the web_task running now (one at a time)
        self.waiting = []  # sound held because you may only have paused
        self.waiting_since = 0.0
        self.waiting_turn = 0
        self.own_ack = False  # he is saying "On it." himself: none of it is played
        self.job_started = 0.0  # when the request in hand was asked for
        self.updated = False  # it has had its one "still ..." update
        self.running_tool = ""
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
        self.verdict_clips = {}  # word -> "Mistake." in the Live voice
        self.update_clips = {}  # "Still reading the page" and friends
        self.ack_clip = b""  # "On it." in the Live voice, recorded once (jarvis/ack.py): played the moment a PC tool is called
        self._no_thinking = set()  # models that refused the thinking setting
        self._turn = None  # timings of the turn in hand (jarvis/turnlog.py)
        self._bad = {}  # model -> time until which it is skipped (it said not found / no quota / no permission)
        self.sight_factory = None  # main.py sets it: send -> Sight (the real screen grabber). None = no sight (tests, SIGHT=0)
        self.captions = None  # main.py sets it: the subtitle bar (jarvis/captions.py Captions). None = no subtitles
        self.local_handler = None  # main.py sets it: text -> spoken answer or None (jarvis/localcmd.try_local): done on the PC, no model
        self.transcribe = None  # main.py sets it: local Whisper, for the second hearing
        self._recent = deque(maxlen=94)  # about 12 s of the mic audio sent to Gemini (128 ms chunks)
        self._last_answer = None  # the newest answer that started playing
        self._cut = None  # (answer, seconds heard, when) of the last answer you stopped
        self._spoken_text, self._spoken_until = "", float("-inf")  # his last finished answer, kept until 3 s after it has played
        self.local_speak = None  # main.py sets it: speaks a sentence with the local voice
        self.local_matcher = None  # main.py sets it (localcmd.matches): would the PC do these words? Looks only
        self.local_reads_only = lambda text: False  # main.py sets it: time and date change nothing
        self.local_owns = None  # main.py sets it: words whose answer only this PC may give (chess)
        self.coach = None  # main.py sets it (jarvis/chesscoach.py): while it listens, this PC's own hearing is used too
        self.one_voice = False  # main.py sets it: our own lines are read by the Live voice, the local voice is the backup
        self._reader = None
        self._running = None  # (loop, conversation, say) of the conversation in progress
        self._reading = False  # one of our lines is being read: the main connection's sound is not played over it
        self._line_lock = None
        self._coach_lines = set()  # the tasks reading (or waiting to read) a chess line
        self._local_talking = False  # the local voice is speaking: no Live sound plays
        self._local_lock = threading.Lock()
        self.local_log = []  # seconds from the end of your speech to the action (data/live-local.csv)
        self.model = None  # the model that last worked
        self._last_audio_end = 0.0
        self._local_busy = 0  # > 0 while the local voice (or the soft tick) is playing: the mic is shut
        self._said = []  # (time, normalised text) of what the local voice said; his own words must never come back as "You:"
        self._player = None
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

    def say_coach(self, text):
        """The coach speaks by itself ("Checking.", a final verdict): in his Live voice, else only on the subtitles."""
        if self.announce(text, verdict=True) is None:
            print(f"(live: no conversation to say it in: {text})")  # one voice: never the local one instead
            if self.captions is not None:
                self._show(text)

    def _show(self, text):
        """Put a line on the captions. A chess verdict also carries a fuller explanation that is shown, not spoken."""
        more = getattr(text, "caption", "")
        if more:
            self.captions.live_reply(more, _speaking_time(more), full=True)
        else:
            self.captions.live_reply(text, _speaking_time(text))

    def announce(self, text, verdict=False):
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
            return asyncio.run_coroutine_threadsafe(self._line(convo, text, say, caption=True, verdict=verdict), loop)
        except RuntimeError:  # the conversation has just ended
            return None

    def _cut_coach(self, player, say):
        """A new move from you: what the coach is still saying, or waiting to say, is dropped."""
        lines = [t for t in self._coach_lines if not t.done()]
        for task in lines:
            task.cancel()
        self._coach_lines.clear()
        if lines:
            player.clear()
            self._last_audio_end = 0.0  # no echo to wait out: your next words go straight through
            if self.captions is not None:
                self.captions.clear()
            say("[live] your new move: the old answer is cut off")

    def _talked_over(self, convo, player, audio, say):
        """On the loop: you spoke while he was talking. This PC hears it; only a new chess move does anything."""
        saying = " ".join([t for at, t in self._said if self.clock() - at < config.ECHO_MEMORY_SECONDS])

        async def run():
            try:
                text = hearing.fix(await asyncio.to_thread(self._hear, audio) or "")
                job = await asyncio.to_thread(self.coach.overheard, text, saying)
            except Exception as err:
                say(f"(live: could not check what you said over him: {err})")
                return
            if job is not None and not convo.done and not stopflag.is_stopped():
                say(f"(live: chess. You said {text!r} over him)")
                self._cut_coach(player, say)
                convo.stage, convo.local_due = None, None
                self._take(convo, player, text, say, lambda _words: job())

        task = asyncio.get_running_loop().create_task(run())
        convo.checks.add(task)
        task.add_done_callback(convo.checks.discard)

    def _queue_line(self, convo, text, say, verdict=False):
        """On the loop: read `text` as a task of its own."""
        task = asyncio.get_running_loop().create_task(self._line(convo, text, say, caption=True, verdict=verdict))  # the subtitle always shows it
        convo.tool_tasks.add(task)
        task.add_done_callback(lambda t, c=convo: self._tool_task_done(t, c))

    async def _line(self, convo, text, say, caption=False, verdict=False):
        """Read one line in the Live voice; the local voice only when Google cannot or has not started in time."""
        if verdict:  # a chess line: your next move cancels it
            self._coach_lines.add(asyncio.current_task())
            asyncio.current_task().add_done_callback(self._coach_lines.discard)
        convo.lines += 1
        convo.deadline = None
        ready = self.clock()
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
                while player.busy() or (not convo.tools_active and not convo.turn_done and convo.answer.started is not None
                                        and not convo.drop_audio):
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
                word, rest = ack.split_verdict(text) if verdict else ("", text)
                clip = self.verdict_clips.get(word, b"")
                if clip:  # the verdict at once, in his voice; the details follow as soon as they are checked
                    for i in range(0, len(clip), RECV_RATE // 5):  # 100 ms pieces, so a stop can still empty the queue
                        play(clip[i:i + RECV_RATE // 5])
                    say(f"[voice] {word!r} clip at +{self.clock() - ready:.2f}s after the verdict was ready")
                else:
                    rest = text
                # WHY a sentence at a time: nothing is played until it has been checked, so short pieces start sooner
                parts = [x for x in re.split(r"(?<=[.?!])\s+", rest) if x] if verdict else [rest]
                for number, part in enumerate(parts, 1):
                    if stopped():
                        break
                    asked = self.clock() - ready
                    try:
                        await self._reader.read(part, play, say)
                    except reader.NotSaid as err:
                        if heard:
                            say(f"(live: reading stopped: {err})")
                        elif verdict or identity.voice() or await asyncio.to_thread(connectivity.reachable):
                            say(f"(live: subtitles only: {err})")  # one voice: Piper is for when Google is out of reach
                            if self.captions is not None:
                                self._show(text)
                        else:
                            say(f"(live: no internet, the local voice reads it: {err})")
                            self._reading = False
                            await asyncio.to_thread(self.say_local, text)
                        break
                    if verdict:
                        marks = getattr(self._reader, "marks", {})
                        say(f"[voice] part {number}/{len(parts)}: asked at +{asked:.2f}s, Google's first sound "
                            f"+{marks.get('sound', 0.0):.2f}s, checked and playing +{marks.get('checked', 0.0):.2f}s, "
                            f"all received +{self.clock() - ready - asked:.2f}s")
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
        for name in ([self.model] if self.model else []) + [m for m in self.models if m != self.model]:
            if self._bad.get(name, 0) > self.clock():
                continue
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
                        session = await cm.__aenter__()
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
                # WHY quota / permission / billing also move on: gemini-4-live may not be free on every key. Jarvis never
                # enables billing: it just uses the next model on the list (and does not retry this one for an hour).
                if any(w in text for w in ("not found", "404", "not supported", "unsupported", "invalid argument", "quota",
                                           "429", "exhausted", "permission", "403", "billing", "free tier", "not available")):
                    say(f"(live: model {name} is not available: {str(err)[:120]})")
                    self._bad[name] = self.clock() + 3600
                    continue
                raise LiveUnavailable(f"could not connect: {str(err)[:200]}") from err
            self.model = name
            say(f"[live] thinking: {'minimal (the model took the setting)' if thought is not None else 'not set'}")
            return cm, session
        raise LiveUnavailable(f"no Live model worked: {str(last)[:200]}")

    async def _converse(self, mic, prefix, say):
        loop = asyncio.get_running_loop()
        convo = _Convo(self.clock)
        types = self._types()
        cm, session = await self._open(lambda lang: live_config(types, self.tool_list, convo.handle, language=lang), say)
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
                    for word in (*UPDATES.values(), UPDATE_OTHER):
                        if word not in self.update_clips:
                            async with self._line_lock:
                                clip = ack.load(self.model, word) or await ack.record(self._reader, self.model, say, word)
                            if clip:
                                self.update_clips[word] = clip
                    for word in ack.VERDICTS:
                        if word not in self.verdict_clips:
                            async with self._line_lock:  # taken one word at a time: a verdict can go in between
                                clip = ack.load(self.model, word) or await ack.record(self._reader, self.model, say, word)
                            if clip:
                                self.verdict_clips[word] = clip
                except Exception as err:
                    say(f"(live: the line reader could not connect yet: {describe(err)})")
            warm = asyncio.create_task(warm_up())
        outq = asyncio.Queue()

        def muted():
            # WHY a running tool no longer mutes: you must be able to say "no, do this instead" while it works.
            # Only a yes/no question (answered through the local recorder) and his own voice mute the line.
            return ((convo.tool_running and confirm.is_asking()) or player.busy() or self._local_busy > 0
                    or self.clock() - self._last_audio_end < config.SPEAK_COOLDOWN)

        source = self._source_factory(mic, muted) if self._source_factory else MicSource(mic, muted)
        verifier = speakerid.current()
        gate = speakerid.StreamGate(verifier, self.clock, say=say) if verifier is not None else None  # speaker lock: see StreamGate

        vad = self.vad_factory() if self.vad_factory else None
        if self.vad_factory and self.transcribe is not None and self.coach is not None:
            talk = TalkOver(self.vad_factory(), lambda audio: loop.call_soon_threadsafe(self._talked_over, convo, player, audio, say))

            def overheard(pcm, is_muted):  # on the mic thread
                talk.feed(pcm, is_muted and (player.busy() or self._reading) and not confirm.is_asking() and self._coach_on())
            source.overheard = overheard

        def to_gemini(chunk):  # runs on the mic thread; the gate holds a voice back until it has been checked
            self._recent.append(chunk)
            level = np.abs(np.frombuffer(chunk, dtype=np.int16)).mean() / 32768.0 if len(chunk) >= 2 else 0.0
            if level > config.LIVE_VOICE_LEVEL:
                convo.last_voice_at = self.clock()  # WHY: restart the silence countdown now, not when the transcript arrives
            for out in (gate.feed(chunk) if gate else [chunk]):
                loop.call_soon_threadsafe(outq.put_nowait, out)
                if vad is not None:
                    # WHY: with the speaker lock on, only speech it confirmed as yours may count as "you spoke". Quiet
                    # parts of a video slip under the lock's level, and they made the 5 s silent-line check reconnect.
                    heard = out if gate is None or gate.yours else bytes(len(out))
                    self._watch_speech(convo, vad, heard)

        def picture(jpeg):  # runs on the sight thread: one screen picture, in memory only
            if not convo.reconnect:
                loop.call_soon_threadsafe(outq.put_nowait, ("video", jpeg))

        def pc_active():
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
        if sight_obj is not None:
            watchers.append(sight_obj)
        for w in watchers:
            w.start()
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
                self._hold_due(convo, player, now, say)
                self._update_due(convo, now, say)
                self._flush_waiting(convo, player, say)
                if convo.pc_hold and not self._maybe_pc(convo):
                    self._release(player, convo, say)
                await self._promise_overdue(convo, player, now, say)
                await self._relay_due(types, convo, player, now, say)
                self._countdown(convo, player, now)
                self._captions_due(convo, now)
                req = convo.request
                slow = convo.screen_seen or "get_time" in convo.acting or (req is not None and (req.problem() or req.figures or req.apart))  # checked whole
                limit = HOLD_FAILED if slow else HOLD_MAX
                if convo.held_since is not None and now - convo.held_since >= limit and not convo.deciding:
                    self._release(player, convo, say)
                    convo.turn_done = True  # Google may never close this turn: without this the line would stay open
                if convo.answer_due is not None and now >= convo.answer_due:
                    self._say_outcome(player, convo, say)
                if convo.silent_due is not None and now >= convo.silent_due and not player.busy() and not convo.tools_active:
                    convo.silent_due = None
                    self._have_said(convo, NO_ANSWER)
                self._local_due(convo, player, now, say)
                waiting_for_google = convo.phrase_at is not None and self._may_reconnect_silent(convo)
                if (convo.deadline is not None and now > convo.deadline and not player.busy() and not convo.tool_running
                        and not waiting_for_google and not self._owes_answer(convo) and not convo.lines and not convo.deciding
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
                if (age > config.LIVE_MAX_SECONDS and not task_running and not player.busy() and not self._still_speaking(convo, now)) or age > config.LIVE_HARD_SECONDS:
                    convo.why_closed = "time limit"
                    break
        finally:
            if net is not None:
                net.cancel()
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
                line, convo.truth = convo.truth, None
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
            self.mark_down()
            page = web_lookup.in_request(convo.request) if convo.request is not None and not convo.request.spoken else None
            if page is not None:  # the page was read: answer from it here instead of giving up
                line = await asyncio.to_thread(web_lookup.local_answer, convo.request.words, page)
                say(f"Jarvis: {line}")
                await asyncio.to_thread(self.say_local, line)
            elif not self.lost_internet or convo.tools_active or convo.actions:  # LiveVoiceLoop says "I'm offline" itself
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

    # --- a line that has gone silent ---
    def _watch_speech(self, convo, vad, pcm):
        """Mic thread: note clear speech (the local voice detector) that Google has not reacted to yet."""
        x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        for i in range(0, len(x) - 511, 512):
            if float(vad.process(x[i:i + 512])) >= CLEAR_SPEECH_PROB:
                convo.spoke_at = self.clock()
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
        if ended is None and now - convo.phrase_at >= PHRASE_MAX_SECONDS:
            ended = convo.phrase_ended = now
        return ended is not None and now - ended >= self.unheard_seconds and self._may_reconnect_silent(convo)

    def _still_speaking(self, convo, now):
        """You were heard a moment ago, so the line stays open. A TV can only hold it for SPEAKING_HOLD_MAX."""
        if now - max(convo.last_voice_at, convo.spoke_at) >= SPEAKING_GRACE:
            convo.held_for_speech = None
            return False
        if convo.held_for_speech is None:
            convo.held_for_speech = now
        return now - convo.held_for_speech < SPEAKING_HOLD_MAX

    def _speech_before_close(self, convo, now):
        last = max(convo.last_voice_at, convo.spoke_at)
        heard = "no speech heard on this line" if last == float("-inf") else f"speech last heard {now - last:.1f} s before"
        return f"[live] closing on silence: {heard}"

    def _countdown(self, convo, player, now):
        """The follow-up countdown starts when the voice has REALLY stopped (not at turn_complete, which comes while a long answer
        is still playing) and restarts whenever you are heard speaking."""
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
            expired = now - convo.window_from > window + (UNCONFIRMED_GRACE if convo.real is None else 0.0)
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
        """How long the line stays open in silence: the model's choice, else by what just happened."""
        if convo.window:
            return convo.window
        usual = idle_seconds()
        job_done = bool(convo.acting - REPEATABLE) and convo.answered and not (convo.request and convo.request.spoken
                                                                              and convo.request.spoken[-1].rstrip().endswith("?"))
        # WHY only with the usual setting: FOLLOWUP_SECONDS or LIVE_FOLLOWUP_SECONDS changed in .env always wins
        return conversation.AFTER_JOB if (job_done or convo.question_answered) and usual == conversation.AFTER_TALK else usual

    # --- is it really you? ---
    def _confirm_due(self, convo, now, say, ending=False):
        """Have this PC's own ears listen to what Google wrote down. Only words they hear keep the line open."""
        if (self.transcribe is None or convo.confirming or convo.deciding or convo.turn_confirmed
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

    def _coach_on(self):
        return self.coach is not None and self.coach.listening()

    def _maybe_pc(self, convo):
        """Might this PC be about to answer these words itself? Then not one sound of Gemini's is played yet."""
        if convo.deciding or convo.early:
            return True
        if convo.local_handled or convo.request is not None or convo.relay is not None or self.local_matcher is None:
            return False
        text = self._utterance(convo)
        if not text:
            return convo.answer.started is None  # his sound came before your words did
        if convo.local_due is None:
            return False
        return (self._coach_on() or self.local_matcher(hearing.fix(text)) or bool(self.local_owns and self.local_owns(text))
                or self._doubtful(convo, text) and self._wants_ears(text, convo))

    def _local_due(self, convo, player, now, say):
        """Your words have settled: a command the PC knows is done here (no model) and Gemini's own tool call and answer for
        these words are dropped, so nothing runs or is said twice. Words that do not fully match stay with Gemini, and so does
        everything once Gemini has already run a tool for them. While the chess coach is on, this PC's own hearing of the
        same words is asked too, and Gemini waits until that is back."""
        if convo.local_due is None or convo.local_handled or convo.deciding or stopflag.is_stopped() or not self._local_ready(convo, now):
            return
        convo.local_due = None
        text = hearing.fix(self._utterance(convo))
        if convo.early is not None and text:
            (template, running), convo.early = convo.early, None
            self._take(convo, player, text, say, lambda words: muscle.settle(template, running, words, self.local_handler))
            return
        if not text or convo.request is not None or convo.tools_active:
            return
        if self._try_resume(convo, player, say):
            return
        if self._coach_on() and self.transcribe is not None:
            # a command this PC knows by name ("open notepad") needs no second hearing
            if not (self.local_matcher and self.local_matcher(text) and not self.coach.owns(text)):
                self._decide_chess(convo, player, text, say)
                return
        elif self._wants_ears(text, convo):
            self._both_ears(convo, player, text, say)
            return
        talking = convo.answer.started is not None and not convo.drop_audio and not _PREAMBLE.match(convo.model_text)
        if self.local_matcher is None:
            if self.local_handler is None or (convo.answer.started is not None and not convo.drop_audio):
                return  # without a way to look first, an answer that has started is never taken over
        elif not self.local_matcher(text) or (talking and self.local_reads_only(text)):
            return
        self._take(convo, player, text, say, self.local_handler)

    def _maybe_early(self, convo, say):
        """Your words so far can only mean one learned job with a tested undo: start it now."""
        if (convo.early is not None or self.local_handler is None or convo.request is not None or convo.local_handled
                or convo.tools_active or stopflag.is_stopped()):
            return
        template = muscle.early(self._utterance(convo))
        if template is None:
            return
        say(f"(live: starting {template!r} before you finish)")
        running = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        convo.early = (template, running.submit(self._call_local, template, say, lambda _words: muscle.replay(template)))
        running.shutdown(wait=False)

    def _doubtful(self, convo, text):
        return convo is not None and (convo.noisy or hearing.doubtful(text))

    def _wants_ears(self, text, convo=None):
        """A command (or words in another language) is checked against this PC's own hearing before anything is done."""
        if self.transcribe is None or self.local_matcher is None or not self._recent or self.local_reads_only(text):
            return False
        return (hearing.looks_command(text) or hearing.foreign(text) or self._doubtful(convo, text)
                or bool(self.local_matcher(text)))

    def _both_ears(self, convo, player, text, say):
        """Google and this PC hear the same sentence. Act on the one that makes sense; ask when both do and differ."""
        def decide(mine):
            if mine == "" and self._doubtful(convo, text):  # this PC heard no words in it: stay silent
                say(f"(live: this PC heard no words in {text!r}: not answering)")
                convo.noisy = True
                return _IGNORE
            if mine:
                convo.noisy = False
            mine = mine or ""
            which = hearing.choose(text, mine, self.local_matcher)
            if which != "google":
                say(f"(live: Google heard {text!r}, this PC heard {mine!r}: {which})")
            if which == "silent":
                return _IGNORE
            if which == "ask":
                both = {hearing.short(text): text, hearing.short(mine): mine}
                return lambda: res.asked(names.ask(list(both), lambda choice: self.local_handler(both[choice])), "")
            words = mine if which == "mine" else text
            if self.local_matcher(words):
                return lambda: self.local_handler(words)
            if which == "mine" and hearing.foreign(text, mine):
                convo.redo = mine  # never answer the other language: he gets your words once this turn is over
                return _IGNORE
            return None
        self._ask_both(convo, player, text, say, decide)

    def _decide_chess(self, convo, player, text, say):
        """Ask this PC's own ears, then: the coach's words are the coach's (no other tool may run for them), else carry on."""
        def decide(mine):
            mine, job = mine or "", None
            try:
                job = self.coach.heard(text, mine)
                if job is not None:
                    say(f"(live: chess. Google heard {text!r}, this PC heard {mine!r})")
                elif not any(self.coach.for_him(t) for t in (text, mine) if t):
                    say(f"(live: not for me, so no answer: {text!r})")
                    return _IGNORE  # the coach is on and this was not said to him
            except Exception as err:
                say(f"(live: the second hearing failed: {err})")
                if self.coach.owns(text):
                    job = self.coach.heard(text, "")
            if job is None and self.local_matcher and self.local_matcher(text):
                return lambda: self.local_handler(text)
            return job
        sure = getattr(self.coach, "sure", None)
        self._ask_both(convo, player, text, say, decide, first=sure and functools.partial(sure, text))

    def _ask_both(self, convo, player, text, say, decide, first=None):
        """Hear the sentence on this PC, then do what `decide(its words)` says: a job, _IGNORE, or None (leave it to him)."""
        audio = b"".join(list(self._recent))  # taken now: a finished turn empties it
        convo.deciding = True
        convo.tools_active += 1
        convo.tool_running = True
        convo.deadline = None

        quick = (not self._coach_on() and config.LOCAL_EARS_WAIT > 0 and intent.harmless(text) and not self._doubtful(convo, text)
                 and not hearing.foreign(text) and bool(self.local_matcher and self.local_matcher(text)))

        async def run():
            job = None
            try:
                if first is not None:  # Google's words may be enough: then this PC does not hear it a second time
                    try:
                        job = await asyncio.to_thread(first)
                    except Exception as err:
                        say(f"(live: reading the board failed: {err})")
                if job is not None:
                    say(f"(live: chess. Google heard {text!r})")
                    convo.checked_len = len(convo.user_text)
                    self._heard_as(convo, None, self.clock())
                else:
                    try:
                        listening = asyncio.ensure_future(asyncio.to_thread(self._hear, audio))  # "" = no words, None = could not listen
                        done, _ = await asyncio.wait({listening}, timeout=config.LOCAL_EARS_WAIT if quick else None)
                        if done:
                            mine = listening.result()
                        else:  # WHY: opening something is harmless, so it does not wait for a slow second hearing
                            say(f"(live: not waiting for the second hearing of {text[:40]!r})")
                            listening.add_done_callback(lambda t: t.cancelled() or t.exception())
                            mine = None
                    except Exception as err:
                        say(f"(live: the second hearing failed: {err})")
                        mine = None
                    job = decide(mine)
                    convo.checked_len = len(convo.user_text)
                    self._heard_as(convo, "" if job is _IGNORE else mine, self.clock())
            finally:
                convo.deciding = False
                convo.tools_active -= 1
                convo.tool_running = convo.tools_active > 0
            try:
                if job is _IGNORE:
                    self._ignore(convo, player)
                elif job is not None:
                    self._take(convo, player, text, say, lambda _words: job())
                else:
                    self._release(player, convo, say)
            finally:
                if convo.turn_waiting:  # Google's turn ended while we listened: finish it now
                    convo.turn_waiting = False
                    await self._on_content(_TURN_END, player, convo, say)

        task = asyncio.get_running_loop().create_task(run())
        convo.tool_tasks.add(task)
        task.add_done_callback(lambda t, c=convo: self._tool_task_done(t, c))

    def _ignore(self, convo, player):
        """Talk that is not for him: nothing is said and no tool runs for it."""
        convo.claimed = convo.local_handled = convo.drop_audio = True
        convo.claimed_at = self.clock()
        convo.local_from = len(convo.user_text)
        convo.held, convo.held_text, convo.held_since, convo.caption_queue, convo.pc_hold = [], "", None, [], False
        convo.promise_due, convo.silent_due, convo.turn_done = None, None, True
        convo.ignored, convo.ignored_at = True, self.clock()
        convo.local_answer, convo.truth, convo.relay, convo.answer_due, convo.early = "", None, None, None, None
        self._turn = convo.stage = None  # nothing was said to him, so it is not a speed figure
        if not convo.turn_confirmed:
            convo.real = False
        player.clear()

    def _hear(self, audio):
        if self.transcribe is None or not audio:
            return None
        return self.transcribe(np.frombuffer(audio, dtype=np.int16).astype(np.float32) / 32768.0)

    def _take(self, convo, player, text, say, handler):
        """This PC answers: Gemini's sound and tool calls for these words are dropped before they are heard."""
        spoke_at = convo.last_user_text_at or self.clock()
        before = convo.drop_audio
        convo.claimed = convo.local_handled = convo.drop_audio = True
        convo.claimed_at = self.clock()
        convo.local_from = len(convo.user_text)
        convo.held, convo.held_text, convo.held_since, convo.caption_queue = [], "", None, []
        convo.pc_hold = False
        convo.promise_due, convo.nudged, convo.silent_due, convo.asked_himself = None, False, None, False
        if self._coach_lines and self._coach_on() and chesstalk.names_a_move(text):
            self._cut_coach(player, say)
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
        own_voice = getattr(answer, "own_voice", False)  # chess: never reworded by Gemini
        more = getattr(answer, "caption", "")
        answer = checkpoint.local(answer) if answer else ""
        if more and answer:
            answer = ack.Line(answer)
            answer.caption = more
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
            self._queue_line(convo, answer, say, verdict=own_voice)
            return None
        if self.local_speak is None or self.local_matcher is None or (config.LOCAL_ANSWER_VOICE == "gemini" and not own_voice):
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
            if convo.deciding:
                await asyncio.sleep(0.02)
                continue
            if self._coach_on() and convo.local_due is not None and self.transcribe is not None and convo.request is None:
                # WHY: with the coach on no tool runs for a sentence until both hearings have been looked at
                if self._local_ready(convo, self.clock()) or time.monotonic() - began > config.LIVE_LOCAL_SETTLE + 1.5:
                    convo.local_due = self.clock()
                    self._local_due(convo, player, self.clock(), say)
                await asyncio.sleep(0.02)
                continue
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
                wait = WORDS_WAIT * 4 if self._coach_on() else WORDS_WAIT  # his call can beat your words
                if not (self._coach_on() or {fc.name for fc in calls} <= LOCAL_TOOLS) or waited >= wait:
                    return False
            elif convo.local_due is None or not (convo.early or self.local_matcher(hearing.fix(text)) or self._wants_ears(text, convo)):
                return False
            elif self._local_ready(convo, self.clock()):
                self._local_due(convo, player, self.clock(), say)
                if not (convo.claimed or convo.deciding):
                    return False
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
        last = self._last_answer
        if last is not None and last.started is not None and (last.ends > at or (last is convo.answer and not last.complete)):
            self._cut = (last, max(0.0, at - last.started), at)  # "continue" will start this sentence again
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

    def _pcm(self, frame):
        arr = np.asarray(frame)
        if arr.dtype != np.int16:
            arr = np.clip(arr * 32768.0, -32768, 32767).astype(np.int16)
        return arr.tobytes()

    async def _send(self, types, outq, convo):
        while True:
            chunk = await outq.get()
            if convo.reconnect:
                continue  # the line is being swapped for a new one: this chunk would go nowhere
            try:
                if isinstance(chunk, tuple):  # ("video", jpeg bytes): one picture of the screen
                    if gamemode.active():
                        continue  # a picture queued just before the game started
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
        """Replace the connection: resume it (tried again after 1, 2 and 4 s), else open a fresh one with a short recap."""
        convo.reconnect = True
        convo.reconnects += 1
        if convo.lost != "go_away":
            say(f"(live: the connection broke: {convo.lost}. Reconnecting)")
        status.publish("reconnecting")
        try:
            await asyncio.wait_for(convo.cm.__aexit__(None, None, None), 3.0)
        except Exception:
            pass
        last = None
        attempts = [(d, convo.handle) for d in (0.0, *self.retry_delays)] if convo.handle else []
        for delay, handle in attempts + [(0.0, None)]:
            await asyncio.sleep(delay)
            recap = "" if handle else self._recap(convo)
            try:
                convo.cm, convo.session = await asyncio.wait_for(
                    self._open(lambda lang: live_config(types, self.tool_list, handle, recap, language=lang), say), CONNECT_TIMEOUT)
            except Exception as err:
                last = describe(err)
                say(f"(live: {'resume' if handle else 'fresh session'} failed: {last})")
                geminilog.record("live", last)
                continue
            self._carry_on(convo, say, fresh=handle is None)
            return
        raise RuntimeError(f"could not reconnect: {last}")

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

    async def _on_content(self, content, player, convo, say):
        if getattr(content, "interrupted", False):
            say(f"[live] Google sent 'interrupted' after: {convo.model_text.strip()[-60:]!r}")
            interruptlog.log("interrupted", trigger="Google sent interrupted", heard=convo.model_text.strip()[-200:])
            convo.cut_by_google = True
            # Gemini heard something while it was answering. What it already sent still plays: only YOU stopping him cuts it.
            convo.drop_audio = convo.ignored  # the old answer is over: the next audio is the new one
        it = getattr(content, "input_transcription", None)
        if it is not None and it.text and _norm(convo.gate.text) == "it":
            convo.gate.clear()
        if it is not None and it.text and self.is_echo(it.text, self.his_words(convo)):
            say(f"(live: dropped {it.text.strip()!r}: that is his own voice coming back through the mic)")
            it = None
        if it is not None and it.text:
            if identity.is_custom():
                it.text = identity.heard(it.text)
            convo.got_anything = True
            self._not_finished(convo, say)
            self._meter(convo, say)
            convo.finished_for_you = False  # new words from you: the next half answer may be finished once too
            convo.silent_due = None
            convo.truth = convo.relay = None  # you are talking: that line is over
            convo.promise_due, convo.nudged = None, False
            convo.asked_himself = convo.prompted = False
            now = self.clock()
            if convo.ignored and now - convo.ignored_at > IGNORE_HOLDS:
                convo.ignored = convo.drop_audio = False  # Google never ended that turn
            # WHY not on every late scrap of transcript: it would let Gemini run what the PC has just done
            if (convo.claimed and not convo.ignored and not convo.local_running and re.search(r"[a-z0-9]", it.text, re.I)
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
            convo.user_text += it.text
            if convo.unchecked_since is None:
                convo.unchecked_since = now
            if not convo.turn_confirmed:
                convo.real = None
            convo.question_answered = False
            # your next words undo what the model decided about the turn before (the end, the hold)
            if (convo.ending or convo.window) and convo.turn_no > convo.control_turn and re.search(r"[a-z0-9]", it.text, re.I):
                if convo.ending:
                    say("[live] you carried on: the conversation stays open")
                convo.ending, convo.window = False, None
            job = convo.job
            if job is not None and convo.request is job.req and now - job.started > 1.5:
                trace.finish(convo.request, "live")  # words said while the job runs are not the job's words
                convo.request, convo.answer_due = None, None
            if convo.request is not None:
                if convo.answered:  # new words after that request: it keeps its own tools, but it is no longer "the" request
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
            if not convo.ignored:
                self._maybe_early(convo, say)
                self._read_ahead(convo)
            if not convo.local_handled and (self.local_handler or self._cut):
                convo.local_due = self.clock() + config.LIVE_LOCAL_SETTLE  # only when the words stop coming: "open youtube" may continue "and search cats"
            status.publish("thinking")
        ot = getattr(content, "output_transcription", None)
        turn = getattr(content, "model_turn", None)
        audio = [p.inline_data.data for p in (turn.parts or []) if p.inline_data and p.inline_data.data] if turn is not None else []
        text = ot.text if ot is not None and ot.text else ""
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
        if (getattr(content, "generation_complete", False) and not convo.deciding
                and (convo.screen_seen or (convo.request is not None and convo.request.apart))):
            # all his words are here (turn_complete only comes after the playing time): check them now, then play
            self._catch_own_question(convo, say)
            self._release(player, convo, say)
        if getattr(content, "turn_complete", False):
            convo.own_ack = False
            if convo.local_due is not None and self.local_matcher is not None:  # Google says you have finished: no need to wait
                self._local_due(convo, player, max(self.clock(), convo.local_due), say)
            if convo.deciding:
                convo.turn_waiting = True
                return
            self._on_voice(*convo.gate.end_turn(), player, convo, say)
            if convo.job is not None and not convo.ending and not convo.decision:
                self._replace_job(convo, say)
            self._catch_own_question(convo, say)
            self._release(player, convo, say)
            if convo.end_asked == convo.turn_no and not convo.ending and conversation.means_goodbye(convo.user_text):
                say(f"[live] ending, because you said: {convo.user_text.strip()[:120]!r}")
                convo.ending, convo.ending_at, convo.decision, convo.control_turn = True, self.clock(), "end", convo.turn_no
            convo.releasing = convo.repeat = False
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
            convo.drop_audio = False
            convo.blocked = set()  # the answer after a reconnect is over: asking for the same thing again is allowed
            if convo.relay is not None and convo.relay["started"]:
                if convo.relay["recorded"]:
                    convo.model_text = ""  # already in the log: this was only the voice
                convo.relay = None
            if not convo.local_handled and not convo.claimed and convo.relay is None:
                if convo.asked_himself:
                    convo.promise_due = self.clock()  # prompt for the tool now
                else:
                    self._check_promise(convo)
                    self._check_silent(convo)
            if convo.local_handled:
                if convo.local_answer:
                    convo.model_text = convo.local_answer
                convo.local_handled, convo.local_answer, convo.local_due = False, "", None
            self._finish_turn(convo, say)
            convo.ignored = False
            convo.audio_seen = False
            if convo.redo:
                words, convo.redo = convo.redo, ""
                convo.claimed = False
                try:
                    await convo.session.send_realtime_input(text=words)
                except Exception as err:
                    say(f"(live: could not send what this PC heard: {describe(err)})")
            if (req is not None and req.handed_back and not req.final and not req.stopped and not convo.tools_active and not convo.outbox
                    and not convo.truth and convo.relay is None and convo.promise_due is None and all(_PREAMBLE.match(x) for x in req.spoken)):
                convo.answer_due = self.clock() + self.no_answer_seconds  # it did something and said nothing: one sentence is owed
            # the line stays open for a follow-up: _countdown closes it idle_seconds() after the last word is really spoken
            convo.turn_done, convo.quiet_since = True, None
            convo.deadline = None
            status.publish("listening")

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

    def _read_ahead(self, convo):
        """What you are saying looks like a PC task: read the front window now, so the first look is ready."""
        if not config.PC_CONTROL or convo.local_handled or convo.tools_active:  # one user of the helper at a time
            return
        words = self._utterance(convo)
        if intent.looks_pc_task(words) and not screenread.is_screen_question(words):
            pc.preread()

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

    def _on_voice(self, text, audio, player, convo, say):
        """His words and sound, as they may go on: play them, hold them to be checked whole, or drop them."""
        if (not text and not audio) or (convo.claimed and convo.relay is None):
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
                if convo.held_since is None:
                    convo.held_since = self.clock()
            elif mode == "play":
                pattern = _PLAN if convo.request is not None else _TOOL_NAMES
                unproven = claims_check.unproven(convo.request, convo.model_text + text, convo.user_text)
                if unproven and not claims_check.unproven(convo.request, convo.model_text, convo.user_text):
                    say(f"(live: not saying {(convo.model_text + text).strip()[-60:]!r}: nothing was run)")
                    player.clear()
                    convo.drop_audio = True
                    self._have_said(convo, claims_check.LINES[unproven])
                claims = chesstalk.model_claims(convo.model_text + text)
                if claims and not chesstalk.model_claims(convo.model_text):
                    self._have_said(convo, checkpoint.NO_CHESS)
                if claims or pattern.search(convo.model_text + text) or _COORDS.search(convo.model_text + text):  # streaming: cut it off
                    player.clear()
                    if convo.tools_active or convo.outbox:
                        convo.acked = True  # a plan instead of "On it.": no more talk until the result
                    else:
                        convo.drop_audio = True
                convo.model_text += text
                convo.answer.text = convo.model_text
                if convo.relay is None and not _PREAMBLE.match(convo.model_text):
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
        user, model = convo.user_text.strip(), convo.model_text.strip()
        if convo.ignored:  # not for him: nothing was answered, so nothing is shown or remembered as an answer
            if user:
                say(f"(live: ignored {user!r})")
            user = model = ""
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
                mistakes.note(user, model)  # so "that was wrong" knows what it was about in Live too
                convo.exchanges += 1
        if model and not _PREAMBLE.match(model):
            convo.question_answered = not model.rstrip().endswith("?") and conversation.is_question(user or convo.last_words)
        if user and not convo.ignored:
            conversation.log(user, convo.decision or "keep talking", self._window(convo))
        convo.decision = ""
        convo.last_words = user or convo.last_words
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
        return not convo.audio_seen and now - convo.last_voice_at < config.LIVE_PAUSE_GRACE

    def _flush_waiting(self, convo, player, say):
        now = self.clock()
        if not convo.waiting or (now - convo.last_voice_at < config.LIVE_PAUSE_GRACE and now - convo.waiting_since < PAUSE_HOLD_MAX):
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
            if (waited < ACK_QUIET or not words or convo.local_due is not None or convo.deciding or convo.early
                    or not (web_lookup.lookup_job(words) or web_agent.web_job(words))):
                return
        self._say_on_it(convo, player, say)

    def _say_on_it(self, convo, player, say):
        """Once per request, and only into silence: it never cuts into an answer or stands in for one."""
        if (not self.ack_clip or convo.acked_clip or convo.claimed or convo.local_handled or convo.ignored or convo.ending
                or convo.answer.started is not None or convo.held or convo.waiting or convo.truth or convo.relay or player.busy()
                or self._reading or self._local_talking or stopflag.is_stopped() or confirm.is_asking()
                or (convo.request is not None and convo.request.spoken and not convo.answered)):
            return
        convo.acked_clip = convo.acked = True
        self._play_clip(convo, player, self.ack_clip, config.LIVE_ACK_TEXT, say)

    def _update_due(self, convo, now, say):
        """A job past AGENT_PROGRESS_SECONDS: one short line about what is really running."""
        req, player = convo.request, self._player
        if (req is None or player is None or convo.updated or not convo.tools_active or now - convo.job_started < config.AGENT_PROGRESS_SECONDS
                or convo.running_tool in QUICK_TOOLS or req.stopped or req.final or convo.ending or convo.local_handled
                or (convo.job is not None and convo.job.replaced) or player.busy() or self._reading or self._local_talking
                or stopflag.is_stopped() or confirm.is_asking()):
            return
        convo.updated = True
        line = UPDATES.get(convo.running_tool, UPDATE_OTHER)
        clip = self.update_clips.get(line)
        if not clip:
            self.soft_cue()
            return
        say(f"Jarvis: {line}.")
        self._play_clip(convo, player, clip, line, say)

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
            convo.deadline, convo.silent_due = None, None
            return
        if not convo.audio_seen:
            convo.audio_seen = convo.got_anything = True
            convo.first_audio_at = self.clock()
        convo.deadline = None
        convo.turn_done = False
        convo.silent_due = None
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
        if self._maybe_pc(convo):
            convo.pc_hold = True
            return "hold"  # the PC may answer these words itself: not one word of his first
        req = convo.request
        if req is not None and req.final and not convo.tools_active and not convo.outbox:
            return "drop"  # one request, one answer: this one has had it
        if claims_check.asks_write(convo.user_text) and not convo.releasing:
            return "hold"  # "saved" and "sent" are checked against the tools before one word is played
        acted = req is not None and (req.figures or any(name not in REPEATABLE or name in _CHECK_FIRST for name in convo.acting))
        if not (acted or convo.screen_seen):
            return "play"  # no action behind this: answers stream exactly as before
        if convo.repeat:
            return "drop"
        if convo.tools_active or convo.outbox:  # still working: "On it." once, nothing else
            return "play" if not convo.acked and convo.ack_bytes < ACK_SECONDS * 2 * RECV_RATE else "drop"
        return "play" if convo.releasing else "hold"

    def _release(self, player, convo, say):
        """Play the held answer, unless it repeats what this request was already told."""
        held, text = convo.held, convo.held_text
        convo.held, convo.held_text, convo.held_since = [], "", None
        convo.pc_hold = False
        if not held and not text:
            return
        if convo.drop_audio or convo.local_handled:
            return
        if convo.request is not None and text and convo.request.already_said(text):
            say(f"(live: not saying that again: {text.strip()[:60]!r})")
            convo.repeat = True
            return
        if convo.request is not None and convo.request.false_claim(text):
            say(f"(live: not saying {text.strip()[:60]!r}: that is not what happened)")
            convo.repeat = True
            self._have_said(convo, convo.request.problem())
            return
        unproven = claims_check.unproven(convo.request, text, convo.user_text) if convo.relay is None else ""
        if unproven:
            say(f"(live: not saying {text.strip()[:60]!r}: nothing was run)")
            convo.repeat = True
            self._have_said(convo, claims_check.LINES[unproven])
            return
        if convo.relay is None and chesstalk.model_claims(text):
            say(f"(live: not saying {text.strip()[:60]!r}: only the chess coach judges moves)")
            convo.repeat = True
            self._have_said(convo, checkpoint.NO_CHESS)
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
                   or convo.silent_due is not None or convo.answering_here)
        return bool(waiting or (convo.answer_due is not None and req is not None and not req.stopped))

    def _catch_own_question(self, convo, say):
        """He asked you for permission himself instead of calling the tool that asks the real yes/no: that is not said, and he
        is prompted for the tool. Your spoken "yes" to his question would approve nothing."""
        text = f"{convo.model_text} {convo.held_text}".strip()
        req = convo.request
        words = convo.user_text.strip() or (req.words if req is not None else "") or convo.last_words
        if (convo.asked_himself or not text or convo.drop_audio or convo.local_handled or convo.tools_active or convo.outbox
                or (req is not None and (req.acted() or req.stopped or req.over))
                or not (checkpoint.asks_permission(text) and checkpoint.wants_action(words))):
            return
        convo.asked_himself = True
        say(f"(live: not saying {text[:60]!r}: the tool asks for permission, not he)")
        convo.held, convo.held_text, convo.held_since, convo.answer_due = [], "", None, None

    def _check_silent(self, convo):
        """A turn with your words ended and nothing at all came back: never leave you with silence."""
        words = convo.user_text.strip()
        if (len(words.split()) < 2 or convo.model_text.strip() or convo.audio_seen or convo.held or convo.waiting or convo.ending or convo.drop_audio
                or convo.request is not None or convo.truth or convo.keep_local or convo.tools_active
                or is_end_phrase(words) or stopflag.is_stop_phrase(words)):
            return
        convo.silent_due = self.clock() + self.no_answer_seconds

    def _check_promise(self, convo):
        """A turn ended. Wait for the tool call when it was only "On it."; after the prompt, any end without one is the end."""
        req = convo.request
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
        if not convo.nudged and not (asked and convo.prompted):
            convo.nudged = True
            convo.prompted = convo.prompted or asked
            say("(live: he asked for permission and called no tool: prompting once)" if asked else
                "(live: he said he was on it and called no tool: prompting once)")
            try:
                await convo.session.send_realtime_input(text=_CALL_IT if asked else _NUDGE)
                convo.promise_due = self.clock() + self.no_answer_seconds
                return
            except Exception:
                pass
        convo.nudged = False
        convo.drop_audio = False
        self._have_said(convo, ONLY_ASKED if convo.prompted else DID_NOTHING)

    def _say_outcome(self, player, convo, say):
        """A tool gave a result and he said nothing about it: have it said, never leave you guessing."""
        if player.busy() or convo.tools_active or convo.held or confirm.is_asking():
            return
        convo.answer_due = None
        if convo.request is not None and web_lookup.in_request(convo.request) is not None and not convo.request.spoken:
            convo.answering_here = True
            task = asyncio.get_running_loop().create_task(self._answer_here(convo, say))
            convo.checks.add(task)
            task.add_done_callback(convo.checks.discard)
            return
        line = convo.request.outcome() if convo.request is not None else ""
        if not line or convo.request.already_said(line):
            return
        say(f"(live: no answer from Google, having the result said: {line})")
        self._have_said(convo, line)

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

    async def _relay_due(self, types, convo, player, now, say):
        """Hand a waiting line to Gemini, in his normal voice. The local voice only when the line is down or he stays silent."""
        if convo.truth and not convo.tools_active and not player.busy() and (convo.turn_done or now - convo.truth_at >= RELAY_WAIT):
            line, convo.truth = convo.truth, None
            if self.one_voice and self._reader is not None:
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
        convo.promise_due, convo.nudged, convo.silent_due = None, False, None

    def _request_for_call(self, convo):
        req = convo.request
        if req is None or req.stopped:
            trace.finish(req, "live")
            req = convo.request = Request(convo.user_text.strip() or convo.last_words)
            req.model = self.model or ""
            req.strict = True
            confirm.new_request_reset()
            convo.acting, convo.acked, convo.ack_bytes, convo.releasing, convo.repeat = set(), False, 0, False, False
            convo.answered = False
            convo.job_started, convo.updated = convo.last_user_text_at or self.clock(), False
        if convo.answer.started is not None or req.spoken or convo.acked_clip:
            convo.acked = True  # he has already said "On it."
        convo.held, convo.held_text, convo.held_since = [], "", None  # another action: what was held was not the final answer
        convo.releasing = convo.repeat = False
        req.final, convo.truth, convo.relay = False, None, None
        convo.promise_due, convo.nudged = None, False
        convo.answer_due = convo.silent_due = None
        return req

    # --- the conversation itself ---
    def _control(self, convo, args, say):
        action = str(args.get("action", "")).strip().lower()
        try:
            seconds = float(args.get("seconds") or 0)
        except (TypeError, ValueError):
            seconds = 0.0
        spoken = bool(convo.model_text.strip())
        if action not in conversation.ACTIONS:
            return f"Unknown action. Use one of: {', '.join(conversation.ACTIONS)}."
        if action == "end":
            words = convo.user_text.strip() or convo.last_words
            if not conversation.means_goodbye(words):
                convo.end_asked = convo.turn_no  # your words may still be arriving: looked at again when the turn ends
                say(f"[live] end refused, not a goodbye: {words[:120]!r}")
                conversation.log(words, "end refused", self._window(convo))
                return ("NOT ENDED: the user has not said goodbye. A finished job is never a reason to end. Say nothing about this: "
                        "answer what they asked, and say nothing more if you already have.")
            say(f"[live] ending, because you said: {words[:120]!r}")
        convo.decision, convo.control_turn = action, convo.turn_no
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
        say(f"[live] conversation: {action}{f' ({convo.window:.0f} s)' if convo.window else ''}")
        owed = action == "end" and (convo.tools_active or convo.outbox or self._owes_answer(convo))
        if spoken and not owed:  # he has already answered in this turn: nothing is said twice
            convo.drop_audio = True
            reply = "Done. You have already spoken: say nothing more."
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
        if self._turn is not None and not convo.ignored:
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
                elif (result := req.gave_up(fc.name)) is None:
                    if fc.name == "web_task":  # one job at a time
                        for old in (convo.job, self._job):
                            if old is not None and old.req is not req and not old.replaced:
                                self._cancel_job(old, print)
                        job = convo.job = self._job = _Job(req, req.words, self.clock())
                    convo.running_tool = fc.name
                    if fc.name in REPEATABLE:
                        result = await self._run_one(fc, req)
                    else:
                        async with convo.action_lock:
                            if (ended := req.gave_up(fc.name)) is not None:  # refused while this one waited its turn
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
        if not req.stopped:
            convo.answer_due = self.clock() + self.no_answer_seconds  # every tool result is owed one spoken answer, reads too

    def _route(self, req, fc):
        """A several-step web job asked for with a single tool goes to web_task, in your own words."""
        steps = ("web_open", "web_click", "web_type", "web_press", "web_look", "open_website")
        if (fc.name in (*steps, "web_task", "web_search") and "web_lookup" in self.tools and features.on("agent")
                and (found := web_lookup.lookup_job(req.words))):  # only reading: one plain lookup, no agent
            if any(name == "web_lookup" for name, _result in req.results):
                return SimpleNamespace(name="web_task_done", args={}, id=fc.id)
            print(f"(live: only a lookup: web_lookup instead of {fc.name})")
            return SimpleNamespace(name="web_lookup", args={"site": found[0], "search": found[1], "question": req.words}, id=fc.id)
        if fc.name in steps and "web_task" in self.tools and features.on("agent") and web_agent.web_job(req.words):
            if any(name == "web_task" for name, _result in req.results):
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

    def _run_tool(self, name, args, req):
        fn = self.tools.get(name)
        if fn is None:
            return res.failed(f"There is no tool called {name}.", "no_tool", say="I cannot do that.")
        intent.set_user_text(req.words)  # thread-local, so it is set here, in the thread that runs the tool
        confirm.set_second_opinion(self._local_hearing)  # only asked for if the tool asks a yes/no
        stopflag.begin_task()  # a newer instruction ("do this instead") cancels this thread at its next action
        try:
            with req.tool():  # the permission to ask you lasts exactly as long as this tool runs
                return res.of(fn(**args))  # @destructive tools ask yes/no inside the function: Gemini can't skip it
        except TypeError as err:
            return res.failed(f"Wrong arguments for {name}: {err}", "bad_arguments")
        except Exception as err:
            return res.failed(f"{name} failed: {err}", "error", say="That did not work.")
        finally:
            intent.set_user_text(None)
            confirm.set_second_opinion(None)

    def _local_hearing(self):
        """Local Whisper's version of your latest words (from the same microphone audio Gemini got)."""
        if self.transcribe is None or not self._recent:
            return None
        audio = np.frombuffer(b"".join(list(self._recent)), dtype=np.int16).astype(np.float32) / 32768.0
        return self.transcribe(audio)


def _speaking_time(text):
    return len(text.split()) / 2.5  # about how long he takes to say it: the subtitles stay that long


class LiveVoiceLoop(VoiceLoop):
    """The normal wake loop, except that after "hey jarvis" Gemini Live handles the whole conversation when it can."""

    def __init__(self, *args, live=None, mic=None, **kw):
        super().__init__(*args, **kw)
        self.live, self.mic = live, mic
        self.local_chat = False  # this chat fell back to the PC: it keeps that one voice until it ends

    def _wait_for_wake(self):
        self.local_chat = False
        return super()._wait_for_wake()

    def _tell_offline(self):
        """Live lost the internet: queue the notice, and say it now when no answer of this PC's is about to follow."""
        go = getattr(self.brain, "go_offline", None)
        if go and getattr(self.live, "lost_internet", False) is True:
            go()
            return True
        return False

    def _record_and_answer(self):
        if self.state is State.LISTENING and self.live is not None and not self.local_chat and self.live.available():
            prefix, self.prefix = list(self.prefix or []), None
            self._enter(State.THINKING, "live conversation")
            try:
                self.live.converse(self.mic, prefix, say=print)
                if self._tell_offline() and (note := self.brain.take_notice()) and self.speaker:
                    self.speaker.speak(note)
                    self.speaker.wait()
                return self._enter(State.IDLE, "live conversation ended")
            except LiveUnavailable as err:
                print(f"(live ears unavailable, using the Whisper path: {err})")
                self._tell_offline()  # main.reply says it after the answer
                self.local_chat = True
                self.prefix = prefix or None
                self._enter(State.LISTENING, "live unavailable")
        return super()._record_and_answer()
