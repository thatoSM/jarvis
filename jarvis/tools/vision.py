"""'What is on my screen?' with a small local vision model (moondream, 1.7 GB, via Ollama). OPT-IN: this tool is only
registered when SCREEN_VISION=1 in .env. The screenshot is sent only to your own Ollama, kept in memory, never saved."""
import base64
import io

from .. import ollama_api


def _grab_png() -> bytes:
    from PIL import ImageGrab  # pillow is already installed for the tray icon
    image = ImageGrab.grab().convert("RGB")
    image.thumbnail((1024, 1024))  # small model, small picture: faster and less VRAM
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def describe_screen(question: str = "Describe what is on this screen.") -> str:
    """Look at the user's screen right now and answer a question about it, using a local vision model. Use ONLY when
    the user asks about their screen. Works offline.

    Args:
        question: What the user wants to know about the screen.
    """
    try:
        png = _grab_png()
    except Exception as err:
        return f"I could not take a screenshot: {err}"
    try:
        text = ollama_api.see(question, base64.b64encode(png).decode())
    except ollama_api.OllamaUnavailable as err:
        return f"I could not look at the screen: {err}. Is the vision model pulled (ollama pull moondream)?"
    return f"(Local vision model, may be wrong.) {text}" if text else "The vision model gave no answer."
