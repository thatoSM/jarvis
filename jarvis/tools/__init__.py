"""Tool registry. To add a tool: write a function with type hints + docstring,
import it here and add it to ALL_TOOLS. Gemini reads the hints/docstring to
learn what the tool does, so keep them accurate."""
from .apps import open_app
from .memory_tools import recall_facts, remember_fact
from .notes import add_note, list_notes, search_notes
from .search import web_search
from .time_tool import get_time

ALL_TOOLS = [
    get_time, open_app, web_search,
    remember_fact, recall_facts,
    add_note, list_notes, search_notes,
]
