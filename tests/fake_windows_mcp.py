"""A pretend Windows-MCP server for the tests: same tool names and arguments as the real one, but it only writes each call
to the file named in FAKE_MCP_LOG. Started by McpClient over stdio, exactly like the real server."""
import json
import os

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("fake-windows-mcp")
SCREEN = os.getenv("FAKE_MCP_SCREEN", "")


def log(name, **args):
    with open(os.environ["FAKE_MCP_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"tool": name, "args": args}) + "\n")
    return f"{name} ok"


def maybe_die():
    """FAKE_MCP_DIE_ONCE=<marker file>: the first call that gets here kills the whole server (a crashed helper)."""
    marker = os.getenv("FAKE_MCP_DIE_ONCE")
    if marker and not os.path.exists(marker):
        open(marker, "w").close()
        os._exit(1)
    if os.getenv("FAKE_MCP_ALWAYS_DIE"):
        os._exit(1)


@mcp.tool(name="Snapshot")
def snapshot(use_dom: bool = False, use_vision: bool = False):
    maybe_die()
    log("Snapshot", use_dom=use_dom, use_vision=use_vision)
    path = os.getenv("FAKE_MCP_SCREEN_FILE")  # a test can change the screen between calls by rewriting this file
    if path and os.path.exists(path):
        text = open(path, encoding="utf-8").read()
    else:
        text = SCREEN or "no screen"
    if use_vision and os.getenv("FAKE_MCP_IMAGE"):  # like the real server: the screenshot comes back as an extra image part
        from mcp.server.fastmcp.utilities.types import Image
        with open(os.environ["FAKE_MCP_IMAGE"], "rb") as f:
            return [text, Image(data=f.read(), format="png")]
    return text


@mcp.tool(name="Click")
def click(loc: list[int], button: str = "left", clicks: int = 1) -> str:
    maybe_die()
    return log("Click", loc=loc, button=button, clicks=clicks)


@mcp.tool(name="Type")
def type_(text: str, loc: list[int], clear: bool = False, press_enter: bool = False) -> str:
    return log("Type", text=text, loc=loc, clear=clear, press_enter=press_enter)


@mcp.tool(name="Shortcut")
def shortcut(shortcut: str) -> str:
    return log("Shortcut", shortcut=shortcut)


@mcp.tool(name="Scroll")
def scroll(direction: str = "down", wheel_times: int = 1, type: str = "vertical", loc: list[int] | None = None) -> str:
    return log("Scroll", direction=direction, wheel_times=wheel_times, type=type, loc=loc)


@mcp.tool(name="Wait")
def wait(duration: int) -> str:
    return log("Wait", duration=duration)


@mcp.tool(name="WaitFor")
def wait_for(condition: str, text: str | None = None, window_name: str | None = None, timeout: float = 10.0,
             interval: float = 0.25, use_dom: bool = False) -> str:
    log("WaitFor", condition=condition, text=text, window_name=window_name, timeout=timeout, use_dom=use_dom)
    if text and os.getenv("FAKE_MCP_NEVER") == text:  # like the real server: a condition that never comes true raises after the timeout
        raise TimeoutError(f"Timed out after {timeout:.2f}s waiting for '{condition}': text {text!r} was absent.")
    return f"WaitFor condition '{condition}' satisfied after 0.10s and 1 attempt(s)."


@mcp.tool(name="PowerShell")
def powershell(command: str) -> str:
    return log("PowerShell", command=command)  # must never be reached through Jarvis


if __name__ == "__main__":
    mcp.run()
