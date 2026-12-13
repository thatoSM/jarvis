"""The 'brain': talks to Gemini. Knows nothing about the terminal, so later
stages can feed it text from speech-to-text instead."""
from google import genai
from google.genai import types

from . import config, memory
from .tools import ALL_TOOLS


class Brain:
    def __init__(self, fresh: bool = False):
        if not config.GEMINI_API_KEY:
            raise RuntimeError("GEMINI_API_KEY missing. Copy .env.example to .env and add your key.")
        # Kept on self: when a genai Client is garbage-collected it closes its HTTP connection,
        # and the chat would then fail with "client has been closed" on the first message.
        self.client = genai.Client(api_key=config.GEMINI_API_KEY)
        # Passing plain Python functions turns on automatic function calling:
        # the SDK runs the tool Gemini picks and feeds the result back to it.
        if fresh:
            memory.clear_messages()
        # Replay saved turns so Jarvis remembers the last conversation
        history = [
            types.Content(role=role, parts=[types.Part(text=text)])
            for role, text in memory.recent_messages(config.HISTORY_LIMIT)
        ]
        self.chat = self.client.chats.create(
            model=config.GEMINI_MODEL,
            history=history,
            config=types.GenerateContentConfig(
                system_instruction=config.system_prompt(),
                tools=ALL_TOOLS,
            ),
        )

    def ask(self, text: str) -> str:
        answer = self.chat.send_message(text).text or "(no reply)"
        # Saved only after success, so a failed call never leaves a lone user turn
        memory.save_message("user", text)
        memory.save_message("model", answer)
        return answer
