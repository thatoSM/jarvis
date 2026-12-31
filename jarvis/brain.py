"""The 'brain': picks between Gemini (online), Groq (online, optional backup) and a local Ollama model (offline), and
falls back to the next one when one fails. Knows nothing about the terminal,
so the voice loops can feed it text from speech-to-text instead."""
from google import genai
from google.genai import types

import time

from . import checkpoint, config, confirm, connectivity, conversation, geminilog, intent, memory, offline, request, screenread, speechclean, thinking, verify
from .groq_brain import GroqBrain
from .ollama_brain import OllamaBrain
from . import stopflag
from .browser import lookup
from .streaming import Interrupted, SentenceStreamer
from .tools import ALL_TOOLS


def _text_of(chunk) -> str:
    """Text parts only: chunk.text prints a warning on chunks that hold a tool call."""
    candidates = chunk.candidates or []
    parts = (candidates[0].content.parts if candidates and candidates[0].content else None) or []
    return "".join(p.text for p in parts if p.text)


TRANSIENT_CODES = {429, 500, 502, 503, 504}


def is_transient(err) -> bool:
    """503 "model is overloaded" and friends: worth another try, unlike a bad key or a bad request."""
    code = getattr(err, "code", None) or getattr(err, "status_code", None)
    if code in TRANSIENT_CODES:
        return True
    text = str(err)
    return any(w in text for w in ("503", "UNAVAILABLE", "overloaded", "RESOURCE_EXHAUSTED"))


def busy(err) -> bool:
    """429 (out of quota) or 503 (overloaded): asking the same model again only wastes time and quota."""
    code = getattr(err, "code", None) or getattr(err, "status_code", None)
    return code in (429, 503) or any(w in str(err) for w in ("503", "UNAVAILABLE", "overloaded", "429", "RESOURCE_EXHAUSTED"))


class GeminiBrain:
    name = "gemini"
    sleep = staticmethod(time.sleep)  # tests replace it so backoff does not wait
    clock = staticmethod(time.monotonic)
    model = None
    _fallback_until = 0.0

    def __init__(self):
        if not config.GEMINI_API_KEY:
            raise RuntimeError("GEMINI_API_KEY missing. Copy .env.example to .env and add your key.")
        # Kept on self: when a genai Client is garbage-collected it closes its HTTP connection,
        # and the chat would then fail with "client has been closed" on the first message.
        self.client = genai.Client(api_key=config.GEMINI_API_KEY)
        self.model = config.GEMINI_MODEL
        self.load_history()

    def load_history(self):
        # Replay saved turns so Jarvis remembers the last conversation
        history = [
            types.Content(role=role, parts=[types.Part(text=text)])
            for role, text in memory.recent_messages(config.HISTORY_LIMIT)
        ]
        # Passing plain Python functions turns on automatic function calling:
        # the SDK runs the tool Gemini picks and feeds the result back to it.
        self.chat = self.client.chats.create(
            model=self.model or config.GEMINI_MODEL,
            history=history,
            config=types.GenerateContentConfig(
                system_instruction=config.system_prompt(),
                tools=[*(request.recorded(f) for f in ALL_TOOLS), conversation.end_conversation],  # the SDK runs these itself: each keeps the request's record
                # PC control chains many calls (look, click, type, look...); the SDK stops at 10 by default
                automatic_function_calling={"maximum_remote_calls": config.PC_MAX_STEPS},  # a dict: the SDK turns it into AutomaticFunctionCallingConfig
            ),
        )

    def _use(self, model: str) -> None:
        if model != self.model:
            first = self.model is None  # built without __init__ (tests): nothing to reload
            self.model = model
            if not first:
                self.load_history()  # a chat is tied to one model: start the new one with the same history

    def ask(self, text: str, on_sentence=None, timings=None) -> str:
        """429 and 503: straight to the lighter model, then give up so Brain falls back to Ollama. Other passing errors
        (500, 502, 504) may be retried (GEMINI_RETRIES). Never retries once a sentence was spoken (the answer would start again from the top)."""
        spoken = []

        def on_spoken(sentence):
            spoken.append(sentence)
            on_sentence(sentence)

        main, light = config.GEMINI_MODEL, config.GEMINI_FALLBACK_MODEL
        models = [main] + ([light] if light and light != main else [])
        if self.clock() < self._fallback_until and len(models) > 1:
            models = models[1:]  # the main model just failed: go straight to the lighter one for a minute
        error = None
        for model in models:
            self._use(model)
            for attempt in range(config.GEMINI_RETRIES + 1):
                try:
                    answer = self._ask_once(text, on_spoken if on_sentence else None, timings)
                except Exception as err:
                    if spoken or not is_transient(err):
                        raise
                    error = err
                    if lookup.in_request(confirm.current()) is not None:
                        self._use(main)
                        raise  # the page is already read: the local model answers from that text, nothing is looked up again
                    if attempt < config.GEMINI_RETRIES and not busy(err):  # never ask a model that just said 429 or 503 again
                        self.sleep(2 ** attempt)  # 1 s, then 2 s
                        continue
                    break
                if model != main:
                    self._fallback_until = self.clock() + config.GEMINI_FALLBACK_HOLD
                else:
                    self._fallback_until = 0.0
                return answer
            if model == main:
                self._fallback_until = self.clock() + config.GEMINI_FALLBACK_HOLD
        self._use(main)
        raise error

    def is_ending(self, words: str, history=(), question=conversation.ENDING_QUESTION):
        """Is the user ending the conversation? Asked of the light model, outside the chat. True, False or None."""
        return self._one_word(question, conversation.ending_input(words, history))

    def answers_yes(self, question: str, words: str):
        """Does this reply to a yes/no question mean yes? True, False or None (neither)."""
        return self._one_word(confirm.ANSWER_QUESTION, confirm.answer_input(question, words))

    def _one_word(self, system: str, contents: str):
        # WHY 10 s: Google refuses any shorter deadline with a 400, so a 6 s one never got an answer
        client = genai.Client(api_key=config.GEMINI_API_KEY, http_options=types.HttpOptions(timeout=10_000))
        reply = client.models.generate_content(
            model=config.GEMINI_FALLBACK_MODEL or config.GEMINI_MODEL, contents=contents,
            config=types.GenerateContentConfig(system_instruction=system, temperature=0,
                                               thinking_config=types.ThinkingConfig(thinking_level="minimal")))
        return conversation.yes_or_no(reply.text)

    def _request_config(self, text):
        """Per request: the thinking level it deserves (see jarvis/thinking.py). The tools are never trimmed: the prompt names them,
        the model calls what it was told about, and the SDK raises KeyError for a tool that is not in this request."""
        try:
            base = self.chat._config
            level = thinking.level_for(text)
            if screenread.is_screen_question(text):
                level = "minimal"  # the screen tool does the careful thinking itself: two more slow rounds around it add nothing
            self.last_thinking = level
            # WHY a time limit: a line that drops half way says nothing at all, and the SDK would wait for ever
            wait = config.GEMINI_TIMEOUT * (2 if level == "high" else 1)
            return base.model_copy(update={"system_instruction": config.system_prompt(),  # a correction or fact saved since the chat began
                                           "thinking_config": types.ThinkingConfig(thinking_level=level),
                                           "http_options": types.HttpOptions(timeout=int(wait * 1000))})
        except Exception:
            return None  # an SDK change must never break asking: fall back to the chat's own settings

    def _ask_once(self, text: str, on_sentence=None, timings=None) -> str:
        cfg = self._request_config(text)
        extra = {"config": cfg} if cfg is not None else {}
        screenread.mark("model start")
        confirm.current().model = self.model or config.GEMINI_MODEL
        if on_sentence is None:  # typed chat with no voice: no reason to stream
            return self.chat.send_message(text, **extra).text or "(no reply)"
        # Streamed so the voice can start on the first sentence. Tool calls still run inside
        # the SDK's automatic function calling (so the @destructive yes/no guard still applies).
        streamer = SentenceStreamer(on_sentence, timings, time.perf_counter())
        for chunk in self.chat.send_message_stream(text, **extra):
            streamer.feed(_text_of(chunk))
        streamer.flush()
        return streamer.text.strip() or "(no reply)"


def _next_step(order, tried) -> str:
    """What the sentence about a failed Gemini says happens now."""
    if tried >= len(order):
        return ""
    return "I'm using my backup brain" if order[tried].name == "groq" else "I'm using my offline brain"


class Brain:
    """prefer="gemini" (default): Gemini first, Ollama if there is no key, no network or a quota error.
    prefer="ollama" (--offline): Ollama first, Gemini only if Ollama is not running."""

    last_activity = None  # when the last question was asked (class default: tests build a Brain without __init__)
    # class-level defaults so a Brain built without __init__ (tests) simply never reports a mode change
    offline, pending_notice, probe = False, None, None
    precheck = None  # main.py's "is there internet?": asked before Gemini, so a lost connection costs no timeout

    DOWN_SECONDS = 60  # after a backend fails, go straight to the other one for this long (no waiting for a timeout every question)

    def __init__(self, fresh: bool = False, prefer: str = None, check_online=None):
        prefer = prefer or config.PREFER_BACKEND
        if fresh:
            memory.clear_messages()
        self.backends = []
        memory.start_context(config.CONTEXT_IDLE_SECONDS)  # a session started after a long break does not replay the old chat
        for name in dict.fromkeys([prefer, "gemini", "groq", "ollama"]):  # preferred first, then the others in this order
            if name == "groq":
                if config.GROQ_API_KEY and not config.FORCE_OFFLINE:  # never Gemini's replacement as the main brain
                    self.backends.append(GroqBrain())
            elif name == "ollama":
                self.backends.append(OllamaBrain())
            elif name == "gemini" and config.GEMINI_API_KEY:
                self.backends.append(GeminiBrain())
        if not self.backends:
            raise RuntimeError("GEMINI_API_KEY missing. Copy .env.example to .env and add your key.")
        self.active = self.backends[0].name  # the backend that answered last
        self.asked_last_turn = False
        self.saved_last_turn = False  # was the last question's answer written to the database?
        self.timings = {}  # seconds to first token / first sentence of the last answer (Ollama only)
        self.clock = time.monotonic
        self.last_activity = None  # when the last question was asked (for the idle context reset)
        self._down = {}  # backend name -> time when we try it again
        self.pending_notice = None  # one spoken line about going offline / back online; main says it after the answer, then clears it
        self.offline = False
        self.probe = check_online or connectivity.reachable  # "is there internet?" (a 2 s TCP connect; tests replace it)
        self.notice = print  # where "using the offline model" messages go (autostart sends stdout to its log)
        # check_online: a function that says whether Gemini can be reached (main passes connectivity.reachable).
        # No internet at start = begin with Ollama, and try Gemini again after DOWN_SECONDS.
        if check_online is not None and self.has("gemini") and self.has("ollama") and not check_online():
            self.mark_down("gemini")
            self.active = "ollama"
            self.notice("(Jarvis: no connection to Gemini, starting with the offline model - answers may be weaker)")
        self.precheck = check_online
        self._refresh_mode()

    def go_offline(self):
        """The internet dropped in the middle of something (Live noticed). The notice is queued once."""
        self.mark_down("gemini")
        self.mark_down("groq")
        self.warm()  # the model on this PC loads while the notice is said
        if not self.offline:
            self.offline = True
            offline.set_offline(True)
            self.pending_notice = offline.spoken_offline()

    def take_over(self):
        """A Live conversation has just ended: what was said there counts as this chat (each backend keeps its own copy)."""
        self.last_activity = self.clock()
        for backend in self.backends:
            backend.load_history()

    def _refresh_mode(self):
        """Offline = running on the local model AND there is no internet. Says so once when that changes."""
        if self.probe is None:
            return
        if self.active == "ollama":
            if self.offline:
                return  # already told; stay offline until Gemini answers again
            now_offline = not self.probe()
        else:
            now_offline = False
        if now_offline != self.offline:
            self.offline = now_offline
            offline.set_offline(now_offline)
            self.pending_notice = offline.spoken_offline() if now_offline else offline.SPOKEN_BACK

    def take_notice(self):
        notice, self.pending_notice = self.pending_notice, None
        return notice

    def has(self, name):
        return any(b.name == name for b in self.backends)

    def mark_down(self, name):
        self._down[name] = self.clock() + self.DOWN_SECONDS

    def _is_down(self, name):
        return self._down.get(name, 0) > self.clock()

    def reset_if_idle(self):
        """After CONTEXT_IDLE_SECONDS without a question the old topic is forgotten, so "what about the other one?" can't
        be answered from a chat nobody remembers. Saved facts and notes are not touched (they live outside the chat)."""
        now = self.clock()
        idle = self.last_activity is not None and now - self.last_activity > config.CONTEXT_IDLE_SECONDS
        self.last_activity = now
        if idle:
            memory.reset_context()
            for backend in self.backends:
                backend.load_history()
            self.notice("(context reset after being idle: old topics forgotten)")
        return idle

    def ask(self, text: str, on_sentence=None) -> str:
        errors = []
        self.reset_if_idle()
        confirm.begin_turn(text)  # yes/no questions are only allowed while answering THIS utterance
        intent.set_user_text(text)  # PC-report tools only answer when this question is about the PC
        try:
            return self._ask(text, on_sentence, errors)
        finally:
            intent.set_user_text(None)
            self.asked_last_turn = confirm.end_turn()

    def _ask(self, text, on_sentence, errors):
        spoken = []  # sentences already handed to the voice by the backend that is trying

        def on_spoken(sentence):
            req = confirm.current()
            if req.told_at == len(req.results):
                return  # a tool has just said its own answer aloud: the model's retelling of it is left out
            sentence = speechclean.scrub(sentence)  # a raw tool name is never read aloud
            sentence = checkpoint.sentence(confirm.current(), sentence) if sentence else ""
            if not sentence:
                return
            spoken.append(sentence)
            on_sentence(sentence)

        if self.precheck and self.has("gemini") and self.has("ollama") and not self._is_down("gemini") and not self.precheck():
            self.mark_down("gemini")
        # A backend that just failed is skipped for a while, unless that would leave nothing to try
        order = [b for b in self.backends if not self._is_down(b.name)] or list(self.backends)
        failed_sentence = ""
        confirm.current().say = on_spoken if on_sentence else None
        for backend in order:
            if stopflag.cancelled():
                raise Interrupted()  # stopped: do not try the next backend
            self.timings = {}
            try:
                if backend.name != self.active:
                    backend.load_history()  # it missed the turns the other backend answered
                answer = backend.ask(text, on_sentence=on_spoken if on_sentence else None, timings=self.timings)
            except Interrupted:
                self.saved_last_turn = False
                raise  # the user talked over us: not a failure, so don't fall back to another backend
            except Exception as err:
                if spoken:
                    # WHY no fallback: he already said the first half out loud. A second backend would start the
                    # answer again from the top, so you would hear two answers glued together.
                    raise RuntimeError(f"{backend.name} stopped half-way through the answer: {err}") from None
                errors.append(f"{backend.name}: {err}")
                self.mark_down(backend.name)
                if backend.name == "gemini":
                    geminilog.record("text", f"{type(err).__name__}: {err}")
                    failed_sentence = geminilog.sentence(err, _next_step(order, len(errors)))
                page = lookup.in_request(confirm.current())
                if page is not None and not spoken:
                    answer = lookup.local_answer(text, page)  # the same text, read by Ollama, else its best sentence
                    if on_sentence:
                        on_sentence(answer)
                    memory.save_message("user", text, False)
                    memory.save_message("model", answer, False)
                    self.saved_last_turn = True
                    return answer
                if len(errors) < len(order):
                    self.notice(f"(Jarvis: {backend.name} failed, trying {order[len(errors)].name}: {err})")
                    if backend.name == "gemini" and on_sentence:
                        on_sentence(failed_sentence)  # said once, straight to the voice: not through on_spoken, so it never blocks the fallback
                continue
            if stopflag.cancelled():
                self.saved_last_turn = False
                raise Interrupted()  # the answer came back after you said stop: never speak it, never save it
            answer = speechclean.scrub(answer) or answer
            if extra := verify.correction(answer):  # the last PC step could not be confirmed but the answer sounds sure: say so
                answer = f"{answer} {extra}"
                if on_sentence:
                    spoken.append(extra)
                    on_sentence(extra)
            if spoken:
                answer = " ".join(spoken)  # already through the checkpoint: what you heard is what is kept
            else:
                answer = checkpoint.answer(confirm.current(), answer)
            self.active = backend.name
            self._refresh_mode()
            if on_sentence:
                self._ask_if_ending(text, memory.recent_messages(4), backend)
            # Saved only after success, so a failed call never leaves a lone user turn
            action = confirm.turn_asked()
            memory.save_message("user", text, action)
            memory.save_message("model", answer, action)
            self.saved_last_turn = True
            return answer
        failure = RuntimeError("; ".join(errors))
        failure.sentence = failed_sentence if failed_sentence else None  # main.py says it aloud
        raise failure

    def is_ending(self, words: str, history=(), first=None):
        """The yes/no question, put to the brain that is answering now (the others when it cannot). None: nobody could say."""
        return self._first_answer(lambda backend: backend.is_ending(words, history), first, "whether you are done")

    def is_surely_ending(self, words: str, history=()):
        """The stricter second question, before hanging up on the first one's word alone."""
        return self._first_answer(lambda backend: backend.is_ending(words, history, conversation.SURE_QUESTION), None, "whether you are done")

    def answers_yes(self, question: str, words: str):
        return self._first_answer(lambda backend: backend.answers_yes(question, words), None, "whether that was a yes")

    def _first_answer(self, ask, first, what):
        first = first or self.active
        order = sorted((b for b in self.backends if not self._is_down(b.name)), key=lambda b: b.name != first)
        for backend in order:
            try:
                answer = ask(backend)
            except Exception as err:
                print(f"({backend.name} could not say {what}: {type(err).__name__}: {str(err)[:100]})")
                continue
            if answer is not None:
                return answer
        return None

    def _ask_if_ending(self, text, history, backend):
        if confirm.current().acted():
            return  # words that started a job are not a goodbye
        conversation.judge(lambda: self.is_ending(text, history, backend.name), getattr(backend, "rewarm", None))

    def warm(self):
        """Called at "hey jarvis". Only a local model needs it (Gemini has nothing to load)."""
        order = [b for b in self.backends if not self._is_down(b.name)] or list(self.backends)
        if order and hasattr(order[0], "warm"):
            order[0].warm()

    def mark_interrupted(self, user_text: str, heard: str) -> None:
        """Keep only what the user actually heard in the history, as a plain (shorter) reply.
        WHY no "[interrupted]" marker: the model read it as a hint to ask "shall I continue?"."""
        note = heard or "…"
        if self.saved_last_turn:
            memory.replace_last_message(note)
        else:  # interrupted while still writing: nothing was saved yet
            memory.save_message("user", user_text, self.asked_last_turn)
            memory.save_message("model", note, self.asked_last_turn)
        self.saved_last_turn = True
        for backend in self.backends:
            if backend.name == self.active:
                backend.load_history()  # its in-memory copy still has the full or half-finished reply
