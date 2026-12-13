"""The 'brain': talks to Gemini. Knows nothing about the terminal, so later
stages can feed it text from speech-to-text instead."""
from google import genai
from google.genai import types

from . import config
from .tools import ALL_TOOLS


class Brain:
    def __init__(self):
        if not config.GEMINI_API_KEY:
            raise RuntimeError("GEMINI_API_KEY missing. Copy .env.example to .env and add your key.")
        client = genai.Client(api_key=config.GEMINI_API_KEY)
        # Passing plain Python functions turns on automatic function calling:
        # the SDK runs the tool Gemini picks and feeds the result back to it.
        self.chat = client.chats.create(
            model=config.GEMINI_MODEL,
            config=types.GenerateContentConfig(
                system_instruction=config.SYSTEM_PROMPT,
                tools=ALL_TOOLS,
            ),
        )

    def ask(self, text: str) -> str:
        return self.chat.send_message(text).text or "(no reply)"
