"""Small non-streaming helpers for the local Ollama server (embeddings and one-shot answers).
Standard library only. The chat brain in ollama_brain.py has its own streaming code."""
import json
import subprocess
import threading
import time
import urllib.error
import urllib.request

from . import config, gpu, gpumanager
from .winproc import NO_WINDOW

_down_until = 0.0  # after a failed call, skip Ollama for a while so tools stay fast offline
_started_at = float("-inf")
_placed = {}  # model -> layers on the card (None = all) when it was last loaded


class OllamaUnavailable(RuntimeError):
    pass


def _post(path: str, body: dict, timeout: float) -> dict:
    """The only function here that touches the network (tests replace it)."""
    request = urllib.request.Request(config.OLLAMA_URL.rstrip("/") + path, json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _call(path: str, body: dict, timeout: float) -> dict:
    global _down_until
    if time.monotonic() < _down_until:
        raise OllamaUnavailable("Ollama was not reachable a moment ago")
    try:
        return _post(path, body, timeout)
    except urllib.error.HTTPError as err:  # 404 = model not downloaded
        raise OllamaUnavailable(f"Ollama error {err.code} (is the model pulled?)") from err
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as err:
        _down_until = time.monotonic() + 20
        raise OllamaUnavailable(f"Ollama is not running ({err})") from err


# ---------- where a model runs ----------
def _loaded(model) -> bool:
    """Is it on the card now? (Its memory is then already counted as used.)"""
    try:
        with urllib.request.urlopen(config.OLLAMA_URL.rstrip("/") + "/api/ps", timeout=1) as response:
            return any(m.get("name") == model and m.get("size_vram") for m in json.load(response).get("models", []))
    except Exception:
        return False


def _blocks(model) -> int:
    """How many layers the model has."""
    try:
        info = _post("/api/show", {"model": model}, 3).get("model_info", {})
        return next(int(value) for name, value in info.items() if name.endswith(".block_count"))
    except Exception:
        return 0


def options(model) -> dict:
    """The same for every call: other options would make Ollama load the model a second time.
    A hot card or a game: all on the processor. A full card: as many layers as fit, the rest on the processor."""
    chosen = {"num_ctx": config.OLLAMA_NUM_CTX, "temperature": 0.3}
    card = gpu.read()
    if card is None:  # no NVIDIA card: Ollama decides by itself
        return chosen
    before = _placed.get(model, "new")
    ok, why = gpumanager.heavy_work_allowed(card)
    if not ok:
        layers = 0
    elif before != "new" and _loaded(model):
        layers = before
    else:
        blocks = _blocks(model)
        layers = gpumanager.layers_on_card(model, blocks, card) if blocks else None  # unknown: Ollama decides
        why = "the graphics card is nearly full"
    if layers != before and layers is not None:
        print(f"(Offline model: {layers} layers on the graphics card, the rest on the processor: {why}.)")
    _placed[model] = layers
    return chosen if layers is None else {**chosen, "num_gpu": layers}


def start(wait: float = 15) -> bool:
    """Start Ollama without a window when it is installed but not running. True once it answers."""
    global _started_at, _down_until
    from .packs import ollama_exe
    exe = ollama_exe()
    if config.UNDER_TEST or exe is None or not any(h in config.OLLAMA_URL for h in ("127.0.0.1", "localhost")):
        return False
    if time.monotonic() - _started_at > 60:  # two callers at once start it once
        _started_at = time.monotonic()
        print("(Starting Ollama for offline use.)")
        subprocess.Popen([exe, "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
    end = time.monotonic() + wait
    while time.monotonic() < end:
        try:
            urllib.request.urlopen(config.OLLAMA_URL.rstrip("/") + "/api/version", timeout=1).close()
            _down_until = 0.0
            return True
        except OSError:
            time.sleep(0.2)
    return False


def embed(texts: list[str], timeout: float = 30) -> list[list[float]]:
    """One vector per text, from the embedding model (nomic-embed-text by default)."""
    data = _call("/api/embed", {"model": config.EMBED_MODEL, "input": texts, "keep_alive": config.OLLAMA_KEEP_ALIVE}, timeout)
    vectors = data.get("embeddings") or []
    if len(vectors) != len(texts):
        raise OllamaUnavailable("Ollama returned the wrong number of embeddings")
    return vectors


def warm_embed() -> None:
    """Load the embedding model in the background, so the next notes search is fast. Best effort."""
    def load():
        try:
            _post("/api/embed", {"model": config.EMBED_MODEL, "input": ["warm"], "keep_alive": config.OLLAMA_KEEP_ALIVE}, 60)
        except Exception:
            pass
    threading.Thread(target=load, daemon=True).start()


def answer(prompt: str, system: str = "", timeout: float = None) -> str:
    """One short answer from the local chat model."""
    messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    data = _call("/api/chat", {"model": config.OLLAMA_MODEL, "messages": messages, "stream": False, "think": False,
                               "keep_alive": config.OLLAMA_KEEP_ALIVE, "options": options(config.OLLAMA_MODEL)},
                 timeout or config.OLLAMA_TIMEOUT)
    return (data.get("message", {}).get("content") or "").strip()
