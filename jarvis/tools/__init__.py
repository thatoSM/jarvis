"""Tool registry. To add a tool: write a function with type hints + docstring,
import it here and add it to ALL_TOOLS. Gemini reads the hints/docstring to
learn what the tool does, so keep them accurate."""
from .. import config, offline
from ..quiet import quiet_mode
from .. import result as res
from .apps import open_app, open_website, windows_search
from .camera_tool import camera_look, camera_watch
from .chess_tool import chess_coach
from .clipboard import CLIPBOARD_TOOLS
from .feature_tool import jarvis_feature
from .files import FILE_TOOLS
from .jobs_tool import JOB_TOOLS
from .memory_tools import clear_chat_history, forget_fact, learn_correction, recall_facts, remember_fact
from .news_tool import NEWS_TOOLS
from .notes import add_note, delete_note, list_notes, search_notes
from .plugin_tool import use_plugin
from .restart import restart_jarvis
from .search import web_search
from .studystash import search_studystash
from .system import internet_speed, pc_setting, system_action, system_check, system_details
from .time_tool import get_time
from .timers import cancel_timer, list_timers, set_timer
from .watcher import close_when_appears, stop_watching_windows, tell_when_appears


def offline_help() -> str:
    """Say what works with no internet and what does not. Use when the user asks what you can do offline."""
    return res.ok(offline.CAPABILITIES, "a fixed list")


ALL_TOOLS = [
    get_time, open_app, open_website, web_search,
    remember_fact, recall_facts, learn_correction,
    add_note, list_notes, search_notes, search_studystash,
    forget_fact, delete_note, clear_chat_history,
    system_check, system_details, system_action,
    set_timer, list_timers, cancel_timer, offline_help, restart_jarvis, quiet_mode,
    tell_when_appears, close_when_appears, stop_watching_windows, chess_coach, camera_look, camera_watch, jarvis_feature, use_plugin, *FILE_TOOLS, *JOB_TOOLS, *CLIPBOARD_TOOLS,
    *NEWS_TOOLS,
]
if config.PC_CONTROL:  # Windows-MCP is started lazily on the first pc_* call, so this costs nothing at start-up
    from .pc import PC_TOOLS
    ALL_TOOLS.extend(PC_TOOLS)
    ALL_TOOLS.extend([windows_search, pc_setting, internet_speed])
    from .skills import pc_run_skill
    ALL_TOOLS.append(pc_run_skill)
from ..browser.agent import BROWSER_TOOLS  # noqa: E402  Playwright itself is only loaded on the first web_* call
ALL_TOOLS.extend(BROWSER_TOOLS)
# Names of tools that ask for a yes/no before running (see jarvis/confirm.py)
DESTRUCTIVE = [f.__name__ for f in ALL_TOOLS if getattr(f, "destructive", False)]
