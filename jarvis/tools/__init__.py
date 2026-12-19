"""Tool registry. To add a tool: write a function with type hints + docstring,
import it here and add it to ALL_TOOLS. Gemini reads the hints/docstring to
learn what the tool does, so keep them accurate."""
from .apps import open_app
from .memory_tools import clear_chat_history, forget_fact, recall_facts, remember_fact
from .notes import add_note, delete_note, list_notes, search_notes
from .search import web_search
from .studystash import search_studystash
from .system import system_action, system_check, system_details
from .time_tool import get_time
from .wikipedia import wikipedia_lookup

ALL_TOOLS = [
    get_time, open_app, web_search, wikipedia_lookup,
    remember_fact, recall_facts,
    add_note, list_notes, search_notes, search_studystash,
    forget_fact, delete_note, clear_chat_history,
    system_check, system_details, system_action,
]
# Names of tools that ask for a yes/no before running (see jarvis/confirm.py)
DESTRUCTIVE = [f.__name__ for f in ALL_TOOLS if getattr(f, "destructive", False)]
