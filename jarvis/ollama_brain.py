"""Offline brain: a local model served by Ollama (https://ollama.com). It uses the same tool
registry as Gemini, so the @destructive yes/no guard still applies to every tool call.
Only the standard library is used (urllib), so there is nothing extra to install."""
import json
import time
import urllib.error
import urllib.request

from . import config, memory
from .tool_schema import clean_arguments, to_ollama_tool
from .tools import ALL_TOOLS

MAX_TOOL_ROUNDS = 4  # a tiny model can loop on tools forever; stop it
SENTENCE_ENDS = ".!?"


class OllamaError(RuntimeError):
    pass


def pop_sentences(buffer: str):
    """Split off every finished sentence. Returns (sentences, unfinished rest)."""
    sentences, start = [], 0
    for i, ch in enumerate(buffer):
        # needs a space/newline after the mark, so "3.14" and "e.g." mid-number don't split
        if ch in SENTENCE_ENDS and i + 1 < len(buffer) and buffer[i + 1].isspace():
            sentences.append(buffer[start:i + 1].strip())
            start = i + 1
    return [s for s in sentences if s], buffer[start:]


class OllamaBrain:
    name = "ollama"

    def __init__(self, host=None, model=None):
        self.host = (host or config.OLLAMA_URL).rstrip("/")
        self.model = model or config.OLLAMA_MODEL
        self.tools = {f.__name__: f for f in ALL_TOOLS}
        self.schemas = [to_ollama_tool(f) for f in ALL_TOOLS]
        self.load_history()

    def load_history(self):
        self.history = [
            {"role": "assistant" if role == "model" else "user", "content": text}
            for role, text in memory.recent_messages(config.HISTORY_LIMIT)
        ]

    def ask(self, text: str, on_sentence=None, timings=None) -> str:
        timings = timings if timings is not None else {}
        start = time.perf_counter()
        messages = [{"role": "system", "content": config.system_prompt()}, *self.history,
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
        said, pending, calls = "", "", []
        for chunk in self._stream(messages):
            message = chunk.get("message", {})
            piece = message.get("content") or ""
            if piece:
                timings.setdefault("first_token", time.perf_counter() - start)
                said += piece
                pending += piece
                done, pending = pop_sentences(pending)
                for sentence in done:
                    self._emit(sentence, on_sentence, timings, start)
            calls += message.get("tool_calls") or []
        if pending.strip():
            self._emit(pending.strip(), on_sentence, timings, start)
        return said.strip(), calls

    @staticmethod
    def _emit(sentence, on_sentence, timings, start):
        timings.setdefault("first_sentence", time.perf_counter() - start)
        if on_sentence:
            on_sentence(sentence)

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
                "keep_alive": "30m",  # keep the model in VRAM between questions
                "options": {"num_ctx": config.OLLAMA_NUM_CTX, "temperature": 0.3}}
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
