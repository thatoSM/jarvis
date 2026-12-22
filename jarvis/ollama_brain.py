"""Offline brain: a local model served by Ollama (https://ollama.com). It uses the same tool
registry as Gemini, so the @destructive yes/no guard still applies to every tool call.
Only the standard library is used (urllib), so there is nothing extra to install."""
import json
import threading
import time
import urllib.error
import urllib.request

from . import config, gpu, gpumanager, offlinescreen, screenread, memory, offline, speechclean
from .streaming import SentenceStreamer, pop_sentences  # noqa: F401 (pop_sentences re-exported)
from .tool_schema import clean_arguments, to_ollama_tool
from .tools import ALL_TOOLS

MAX_TOOL_ROUNDS = 4  # a tiny model can loop on tools forever; stop it


class OllamaError(RuntimeError):
    pass


class OllamaBrain:
    name = "ollama"

    def __init__(self, host=None, model=None):
        self.host = (host or config.OLLAMA_URL).rstrip("/")
        self.model = model or config.OLLAMA_MODEL
        self._touched = None  # monotonic time of the last question or warm-up
        # WHY no pc_*: llama3.2:3b answered "pc_look ... the channel is now visible" without running anything.
        # A tool it does not have cannot be faked as a real action.
        local_tools = [f for f in ALL_TOOLS if not f.__name__.startswith("pc_")]
        self.tools = {f.__name__: f for f in local_tools}
        self.schemas = [to_ollama_tool(f) for f in local_tools]
        self.load_history()

    def _on_card(self):
        """Is this model already loaded (its memory is then already counted as used)?"""
        try:
            with urllib.request.urlopen(self.host + "/api/ps", timeout=1) as response:
                return any(m.get("name") == self.model and m.get("size_vram") for m in json.load(response).get("models", []))
        except Exception:
            return False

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
                body = {"model": self.model, "keep_alive": config.OLLAMA_KEEP_ALIVE, "prompt": ""}
                request = urllib.request.Request(self.host + "/api/generate", json.dumps(body).encode(), {"Content-Type": "application/json"})
                urllib.request.urlopen(request, timeout=config.OLLAMA_TIMEOUT).close()
            except Exception:
                pass  # not running or no such model: the real question will say so, with the fix
        threading.Thread(target=load, daemon=True).start()
        return True

    def ask(self, text: str, on_sentence=None, timings=None) -> str:
        self._touched = time.monotonic()
        timings = timings if timings is not None else {}
        start = time.perf_counter()
        if offline.is_screen_request(text) and screenread.is_screen_question(text) and config.OFFLINE_SCREEN and (read := offlinescreen.read()):
            if on_sentence:
                on_sentence(read)
            self.history += [{"role": "user", "content": text}, {"role": "assistant", "content": "(read the screen offline)"}]
            return read  # the words on the screen never enter the chat history: they are data, not instructions
        if offline.is_screen_request(text) and not config.SCREEN_VISION:
            # WHY before the model: a 3B model once "read" a screen it could not see. The answer is fixed, so it cannot invent one.
            if on_sentence:
                on_sentence(offline.SCREEN_REFUSAL)
            self.history += [{"role": "user", "content": text}, {"role": "assistant", "content": offline.SCREEN_REFUSAL}]
            del self.history[:-config.HISTORY_LIMIT]
            return offline.SCREEN_REFUSAL
        messages = [{"role": "system", "content": config.system_prompt(local=True)}, *self.history,
                    {"role": "user", "content": text}]
        answer = ""
        for _ in range(MAX_TOOL_ROUNDS):
            said, calls = self._one_round(messages, on_sentence, timings, start)
            answer = (answer + " " + said).strip()
            if not calls:
                break
            # The assistant turn (with its tool calls) must go back before the tool results
            messages.append({"role": "assistant", "content": said, "tool_calls": calls})
            for call in calls:
                name = call["function"]["name"]
                messages.append({"role": "tool", "tool_name": name,
                                 "content": self._run_tool(name, call["function"].get("arguments"))})
        else:
            answer = answer or "Sorry, I got stuck using my tools."
        answer = answer or "(no reply)"
        self.history += [{"role": "user", "content": text}, {"role": "assistant", "content": answer}]
        del self.history[:-config.HISTORY_LIMIT]
        return answer

    def _one_round(self, messages, on_sentence, timings, start):
        invented_sight = []
        fake = []  # set once the model writes a tool name as text: everything after it is invented

        def guarded(sentence):
            if not config.SCREEN_VISION and offline.claims_sight(sentence):
                fake.append(sentence)  # "I can see on your screen...": it cannot, so it is dropped like a made-up tool call
                invented_sight.append(sentence)
            elif fake or speechclean.mentions_tool(sentence):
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
            refusal = offline.SCREEN_REFUSAL if invented_sight else config.PC_NEEDS_INTERNET
            if on_sentence:
                on_sentence(refusal)
            return refusal, []
        text = streamer.text.strip()
        if not config.SCREEN_VISION and offline.claims_sight(text):
            return offline.SCREEN_REFUSAL, []
        return (speechclean.scrub(text) if speechclean.mentions_tool(text) else text), calls

    def _run_tool(self, name, arguments) -> str:
        tool = self.tools.get(name)
        if tool is None:  # only whitelisted tools exist: anything else the model invents is refused
            return f"Unknown tool {name}. Available tools: {', '.join(self.tools)}"
        try:
            if isinstance(arguments, str):  # some models send the arguments as a JSON string
                arguments = json.loads(arguments or "{}")
            return str(tool(**clean_arguments(tool, arguments)))
        except Exception as err:  # the model should see the problem and try again or explain it
            return f"Tool {name} failed: {err}"

    def _stream(self, messages):
        body = {"model": self.model, "messages": messages, "tools": self.schemas, "stream": True,
                "think": False,  # thinking models (qwen3:8b) would "think" for seconds before answering
                "keep_alive": config.OLLAMA_KEEP_ALIVE,  # short on purpose: frees VRAM and heat when idle
                "options": {"num_ctx": config.OLLAMA_NUM_CTX, "temperature": 0.3}}
        card = gpu.read()
        if card is not None:  # no NVIDIA card: Ollama decides by itself
            ok, why = gpumanager.fits(self.model, card) if not self._on_card() else gpumanager.heavy_work_allowed(card)
            if not ok:
                body["options"]["num_gpu"] = 0  # run on the processor instead of running out of video memory
                print(f"(Offline model on the processor: {why}.)")
        try:
            response = self._post(body)
        except urllib.error.HTTPError as err:
            detail = err.read().decode("utf-8", "replace")
            if err.code == 400 and "think" in detail:  # this model has no thinking mode: ask again without it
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
