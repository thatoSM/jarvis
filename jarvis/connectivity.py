"""Is the internet (and Gemini) reachable right now? One short TCP connect, no data sent, so it is free and quick.
Used at startup to decide whether to begin with the local Ollama model."""
import socket

GEMINI_HOST = "generativelanguage.googleapis.com"


def reachable(host=GEMINI_HOST, port=443, timeout=1.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:  # no Wi-Fi, no DNS, blocked: all mean "use the offline model"
        return False
