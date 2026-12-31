"""Offline brain: a local model served by Ollama (https://ollama.com). It uses the same tool
registry as Gemini, so the @destructive yes/no guard still applies to every tool call.
Only the standard library is used (urllib), so there is nothing extra to install."""
import json
import re
import threading
import time
import urllib.error
import urllib.request

from . import config, confirm, conversation, intent, mistakes, request, ollama_api, offlinescreen, screenread, memory, offline, speechclean, encyclopedia, facts
from .streaming import SentenceStreamer, pop_sentences  # noqa: F401 (pop_sentences re-exported)
from .tool_schema import clean_arguments, to_ollama_tool
from .tools import ALL_TOOLS
from .tools.jobs_tool import JOB_TOOLS
from .tools.clipboard import CLIPBOARD_TOOLS
from .tools.news_tool import NEWS_TOOLS

MAX_TOOL_ROUNDS = 4  # a tiny model can loop on tools forever; stop it


ONLINE_ONLY = ("web_search", "search_studystash", "open_website", "camera_look", "camera_watch")  # not offered with no internet: a tool it cannot use only invites guessing


# these descriptions are sent only when you speak of the thing: with every question they would not fit the small model's memory
_ON_REQUEST = (
    (re.compile(r"clipboard|\bcop(?:y|ie[ds]|ying)\b|\bpaste", re.I), tuple(f.__name__ for f in CLIPBOARD_TOOLS)),
    (re.compile(r"\bnews\b|\bheadlines?\b|\bwatch", re.I), tuple(f.__name__ for f in NEWS_TOOLS)),
    (re.compile(r"\bquiet|\bdisturb|\bsilent|\bsilence|\bhush|talk again|\burgent", re.I), ("quiet_mode",)),
)


def local_tool_functions():
    """WHY no pc_* and no web_* page tools: a small model claimed actions it never ran, and their long descriptions filled
    most of its 4096-token memory and slowed every answer. No use_plugin: that memory is full."""
    return [f for f in ALL_TOOLS if not f.__name__.startswith("pc_") and f.__name__ not in ("camera_look", "camera_watch", "jarvis_feature", "use_plugin")  # the camera needs Gemini
            and f not in JOB_TOOLS  # they need the internet; routines work by voice without them
            and (not f.__name__.startswith("web_") or f.__name__ == "web_search")]


def _empty_reply(sentence, question):
    """"{}" (a botched tool call), or the "needs internet for the PC" line parroted at a question."""
    text = sentence.strip()
    return bool(re.fullmatch(r"[\[\]{}()\s\"'.:,]*", text)) or bool(question and len(text) > 12 and text in config.PC_NEEDS_INTERNET)


class OllamaError(RuntimeError):
    pass


class OllamaBrain:
    name = "ollama"

    def __init__(self, host=None, model=None):
        self.host = (host or config.OLLAMA_URL).rstrip("/")
        self.model = model or config.OLLAMA_MODEL
        self._touched = None  # monotonic time of the last question or warm-up
        local_tools = local_tool_functions()
        self.tools = {f.__name__: request.recorded(f) for f in local_tools}
        self.schemas = [to_ollama_tool(f) for f in local_tools]
        self.load_history()

    def load_history(self):
        self.history = [
            {"role": "assistant" if role == "model" else "user", "content": text}
            for role, text in memory.recent_messages(config.HISTORY_LIMIT)
        ]

    WARM_AFTER = 30  # seconds: Ollama unloads the model OLLAMA_KEEP_ALIVE after the last use, so ask again only after a pause

    def warm(self):
        """Load the model into memory in the background (an empty request). Called when "hey jarvis" is heard:
        loading takes seconds on a 3B model and happens while you are still talking, instead of after."""
        now = time.monotonic()
        if self._touched is not None and now - self._touched < self.WARM_AFTER:
            return False  # used a moment ago: still loaded
        self._touched = now

        def load():
            try:
                self._post(self._request_body([])).close()  # the same settings as a question, or it would be loaded twice
            except Exception:
                pass  # not running or no such model: the real question will say so, with the fix
        threading.Thread(target=load, daemon=True).start()
        return True

    def is_ending(self, words: str, history=(), question=conversation.ENDING_QUESTION):
        """One short question to the model, with no tools: is the user ending the conversation? True, False or None."""
        return self._one_word(question, conversation.ending_input(words, history))

    def answers_yes(self, question: str, words: str):
        return self._one_word(confirm.ANSWER_QUESTION, confirm.answer_input(question, words))

    def _one_word(self, system: str, contents: str):
        body = self._request_body([{"role": "system", "content": system}, {"role": "user", "content": contents}])
        del body["tools"]
        body["stream"] = False
        body["options"] = {**body["options"], "temperature": 0, "num_predict": 8}
        with self._post_checked(body) as response:
            return conversation.yes_or_no(json.load(response).get("message", {}).get("content"))

    def rewarm(self):
        """The question above threw the chat's prompt out of Ollama's memory: read it in again while he talks, or the next
        answer starts seconds later."""
        body = self._request_body([{"role": "system", "content": config.system_prompt(local=True)}, *self.history])
        body["stream"] = False
        body["options"] = {**body["options"], "num_predict": 1}
        self._post(body).close()

    def ask(self, text: str, on_sentence=None, timings=None) -> str:
        self._touched = time.monotonic()
        timings = timings if timings is not None else {}
        start = time.perf_counter()
        if offline.is_screen_request(text) and screenread.is_screen_question(text) and config.OFFLINE_SCREEN and (read := offlinescreen.read()):
            if on_sentence:
                on_sentence(read)
            self.history += [{"role": "user", "content": text}, {"role": "assistant", "content": "(read the screen offline)"}]
            return read  # the words on the screen never enter the chat history: they are data, not instructions
        if offline.is_screen_request(text):
            # WHY before the model: a 3B model once "read" a screen it could not see. The answer is fixed, so it cannot invent one.
            if on_sentence:
                on_sentence(offline.SCREEN_REFUSAL)
            self.history += [{"role": "user", "content": text}, {"role": "assistant", "content": offline.SCREEN_REFUSAL}]
            del self.history[:-config.HISTORY_LIMIT]
            return offline.SCREEN_REFUSAL
        fact = facts.is_fact_question(text)
        if fact and not mistakes.corrected(text) and (found := encyclopedia.answer(text)):  # quoted from the article, not written by the model
            if on_sentence:
                on_sentence(found)
            self.history += [{"role": "user", "content": text}, {"role": "assistant", "content": found}]
            del self.history[:-config.HISTORY_LIMIT]
            return found
        question = fact or text.rstrip().endswith("?")
        used_tool, labelled, speak = [], [], on_sentence
        if fact and speak:
            def on_sentence(sentence):  # an answer out of the model's head says so before it is heard
                if not used_tool and not labelled:
                    labelled.append(True)
                    sentence = facts.label(sentence)
                speak(sentence)
        messages = [{"role": "system", "content": config.system_prompt(local=True, asked=text)}, *self.history,
                    {"role": "user", "content": text}]
        answer = ""
        for _ in range(MAX_TOOL_ROUNDS):
            said, calls = self._one_round(messages, on_sentence, timings, start, question=question, acted=bool(used_tool))
            answer = (answer + " " + said).strip()
            if not calls:
                break
            used_tool.append(True)
            # The assistant turn (with its tool calls) must go back before the tool results
            messages.append({"role": "assistant", "content": said, "tool_calls": calls})
            for call in calls:
                name = call["function"]["name"]
                messages.append({"role": "tool", "tool_name": name,
                                 "content": self._run_tool(name, call["function"].get("arguments"))})
        else:
            answer = answer or "Sorry, I got stuck using my tools."
        answer = answer or "(no reply)"
        if fact and not used_tool and answer != offline.DONT_KNOW:
            answer = facts.label(answer)
        self.history += [{"role": "user", "content": text}, {"role": "assistant", "content": answer}]
        del self.history[:-config.HISTORY_LIMIT]
        return answer

    def _one_round(self, messages, on_sentence, timings, start, question=False, acted=False):
        invented_sight, invented_action = [], []
        fake = []  # set once the model writes a tool name as text: everything after it is invented

        def guarded(sentence):
            if offline.claims_sight(sentence):
                fake.append(sentence)  # "I can see on your screen...": it cannot, so it is dropped like a made-up tool call
                invented_sight.append(sentence)
            elif not acted and offline.claims_done(sentence):
                fake.append(sentence)
                invented_action.append(sentence)
            elif fake or speechclean.mentions_tool(sentence) or _empty_reply(sentence, question):
                fake.append(sentence)  # dropped: never spoken
            elif on_sentence:
                on_sentence(sentence)

        streamer, calls = SentenceStreamer(guarded, timings, start), []
        for chunk in self._stream(messages):
            message = chunk.get("message", {})
            streamer.feed(message.get("content") or "")
            calls += message.get("tool_calls") or []
        streamer.flush()
        if fake and not calls:
            # It described an action it never ran. Say the truth instead.
            if invented_sight:
                refusal = offline.SCREEN_REFUSAL
            elif invented_action:
                refusal = offline.NOT_DONE
            else:  # a question about the world has nothing to do with the PC: admit it instead
                refusal = offline.DONT_KNOW if question or any(_empty_reply(x, question) for x in fake) else config.PC_NEEDS_INTERNET
            if on_sentence:
                on_sentence(refusal)
            return refusal, []
        text = streamer.text.strip()
        if not calls and not acted and offline.claims_done(text):
            return offline.NOT_DONE, []
        if offline.claims_sight(text):
            return offline.SCREEN_REFUSAL, []
        return (speechclean.scrub(text) if speechclean.mentions_tool(text) else text), calls

    def _run_tool(self, name, arguments) -> str:
        tool = self.tools.get(name)
        if tool is None:  # only whitelisted tools exist: anything else the model invents is refused
            return f"Unknown tool {name}. Available tools: {', '.join(self.tools)}"
        try:
            if isinstance(arguments, str):  # some models send the arguments as a JSON string
                arguments = json.loads(arguments or "{}")
            intent.set_local(True)
            return str(tool(**clean_arguments(tool, arguments)))
        except Exception as err:  # the model should see the problem and try again or explain it
            return f"Tool {name} failed: {err}"
        finally:
            intent.set_local(False)

    def _request_body(self, messages):
        hidden = ONLINE_ONLY if offline.is_offline() or config.FORCE_OFFLINE else ()
        said = " ".join([m.get("content") or "" for m in messages if m.get("role") == "user"][-2:])  # two: "yes, do that"
        for words, names in _ON_REQUEST:
            if not words.search(said):
                hidden += names
        return {"model": self.model, "messages": messages, "stream": True,
                "tools": [t for t in self.schemas if t["function"]["name"] not in hidden],
                "think": False,  # thinking models would "think" for seconds before answering
                "keep_alive": config.OLLAMA_KEEP_ALIVE,  # short on purpose: frees VRAM and heat when idle
                "options": ollama_api.options(self.model)}

    def _stream(self, messages):
        body = self._request_body(messages)
        try:
            response = self._post(body)
        except urllib.error.HTTPError as err:
            detail = err.read().decode("utf-8", "replace")
            if err.code == 404 and self.model != config.OLLAMA_FALLBACK_MODEL:  # not downloaded: an older install has the small one
                print(f"(Offline brain: {self.model} is not downloaded, using {config.OLLAMA_FALLBACK_MODEL}.)")
                body["model"] = config.OLLAMA_FALLBACK_MODEL
                try:
                    response = self._post(body)
                except urllib.error.HTTPError:
                    raise self._http_error(err, detail) from None  # neither is there: name the one that was asked for
                self.model = body["model"]
            elif err.code == 400 and "think" in detail:  # this model has no thinking mode: ask again without it
                body.pop("think")
                response = self._post_checked(body)
            else:
                raise self._http_error(err, detail) from None
        except urllib.error.URLError as err:
            raise OllamaError(f"Ollama is not running at {self.host} ({err.reason}). "
                              "Open the Ollama app (or run `ollama serve`), then try again.") from None
        with response:
            for line in response:
                if not line.strip():
                    continue
                chunk = json.loads(line)
                if chunk.get("error"):
                    raise OllamaError(chunk["error"])
                yield chunk

    def _post(self, body):
        request = urllib.request.Request(self.host + "/api/chat", json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
        try:
            return urllib.request.urlopen(request, timeout=config.OLLAMA_TIMEOUT)
        except urllib.error.HTTPError:
            raise
        except urllib.error.URLError:
            if not ollama_api.start():
                raise
            return urllib.request.urlopen(request, timeout=config.OLLAMA_TIMEOUT)

    def _post_checked(self, body):
        try:
            return self._post(body)
        except urllib.error.HTTPError as err:
            raise self._http_error(err, err.read().decode("utf-8", "replace")) from None

    def _http_error(self, err, detail):
        if err.code == 404:
            return OllamaError(f"Model {self.model} is not downloaded. Run:  ollama pull {self.model}")
        return OllamaError(f"Ollama error {err.code}: {detail[:200]}")


def status(host=None, model=None):
    """Returns (running, model_installed). Used by the doctor and the benchmark."""
    host = (host or config.OLLAMA_URL).rstrip("/")
    model = model or config.OLLAMA_MODEL
    try:
        with urllib.request.urlopen(host + "/api/tags", timeout=2) as response:
            names = {m.get("name") for m in json.load(response).get("models", [])}
    except Exception:
        return False, False
    # "qwen3" means "qwen3:latest" to Ollama
    return True, model in names or (":" not in model and model + ":latest" in names)
