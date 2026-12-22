"""Small non-streaming helpers for the local Ollama server (embeddings and one-shot answers).
Standard library only. The chat brain in ollama_brain.py has its own streaming code."""
import json
import threading
import time
import urllib.error
import urllib.request

from . import config

_down_until = 0.0  # after a failed call, skip Ollama for a while so tools stay fast offline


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


def answer(prompt: str, system: str = "") -> str:
    """One short answer from the local chat model (llama3.2:3b is the intended small default)."""
    messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    data = _call("/api/chat", {"model": config.OLLAMA_MODEL, "messages": messages, "stream": False,
                               "keep_alive": config.OLLAMA_KEEP_ALIVE,
                               "options": {"num_ctx": config.OLLAMA_NUM_CTX, "temperature": 0.3}},
                 config.OLLAMA_TIMEOUT)
    return (data.get("message", {}).get("content") or "").strip()


def see(question: str, image_b64: str) -> str:
    """Ask the local vision model (moondream) about one picture. Opt-in: see config.SCREEN_VISION."""
    data = _call("/api/chat", {"model": config.VISION_MODEL, "stream": False, "keep_alive": config.OLLAMA_KEEP_ALIVE,
                               "messages": [{"role": "user", "content": question, "images": [image_b64]}]},
                 config.OLLAMA_TIMEOUT)
    return (data.get("message", {}).get("content") or "").strip()
