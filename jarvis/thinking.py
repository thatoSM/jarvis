"""How hard Gemini should think, and which tools it needs, for ONE request (speed: a small request must not pay for a big one).

  none     local commands (jarvis/localcmd.py): no model at all
  minimal  short, safe tasks with a clear target ("open notepad", "what is 2 plus 2")
  high     multi-step tasks, maths, reading the screen, anything that asks a yes/no, and any step that failed
Gemini 3 models take thinking_level; a model that does not know it simply ignores our request (the SDK error is caught by the caller)."""
import re

HARD_WORDS = ("solve", "calculate", "equation", "maths", "math", "domain", "range", "integral", "derivative", "prove", "explain why",
              "step by step", "read this", "what does this say", "on the screen", "my screen", "then", "and then", "after that", "first",
              "delete", "remove", "uninstall", "install", "send", "post", "email", "buy", "pay", "close", "overwrite", "format")
PC_WORDS = ("screen", "click", "type", "window", "tab", "notepad", "browser", "chrome", "edge", "firefox", "calculator", "excel", "word",
            "paint", "scroll", "press", "website", "page", "solve this", "read this", "what does this say", "this question", "open", "go to",
            "search", "look at", "show me how", "type in", "fill", "download")
failed_recently = False  # set by the PC tools when a step reported NOT VERIFIED / failed: the next request thinks harder


def level_for(text, failed=None):
    low = (text or "").lower()
    global failed_recently
    if failed is None:
        failed, failed_recently = failed_recently, False  # a failure makes only the NEXT request think harder
    if failed or any(re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", low) for w in HARD_WORDS) or len(low.split()) > 25:
        return "high"
    return "minimal"


REASON_WORDS = ("solve", "calculate", "equation", "maths", "math", "integral", "derivative", "prove", "explain why", "step by step")


def is_reasoning(text):
    """A hard question with no PC action in it (maths, proofs, step-by-step): Live hands it to the text model with high thinking."""
    low = (text or "").lower()
    return not needs_pc(low) and any(re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", low) for w in REASON_WORDS)


def needs_pc(text):
    low = (text or "").lower()
    return any(re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", low) for w in PC_WORDS)


def select_tools(all_tools, text):
    """Only the tools the request can need: the PC tools (many, with long descriptions) are left out of a plain question."""
    if needs_pc(text):
        return list(all_tools)
    return [f for f in all_tools if not getattr(f, "__name__", "").startswith("pc_") and f.__name__ not in ("describe_screen",)]
