"""A tiny MCP client: starts the Windows-MCP server (https://github.com/CursorTouch/Windows-MCP, MIT licence)
as a child process and lets the rest of Jarvis call its tools like normal Python functions.

MCP (Model Context Protocol) is a standard way for a program to offer tools to an AI. Here Jarvis is the
client and Windows-MCP is the server that really moves the mouse and types. They talk over the child
process's stdin/stdout. The server is started the first time a PC tool is used, not when Jarvis starts."""
import asyncio
import atexit
import os
import shlex
import shutil
import sys
import threading
import time

from . import config, winhide
from .winproc import NO_WINDOW


# Server tools that only LOOK, so they are safe to repeat when the helper died in the middle of one
READ_ONLY_TOOLS = {"Snapshot", "Screenshot", "Wait", "WaitFor", "Scrape"}


class PcError(RuntimeError):
    """The PC-control server is missing, crashed, timed out or reported an error. The message is safe to say aloud."""


def uv_command() -> list:
    """The uv program as a command list. WHY: never `pythonw -m uv`. uv's __main__ runs uv.exe with subprocess and no
    "no window" flag, so under pythonw uv.exe gets a console of its own and its stdin/stdout are that console, not our pipes:
    the MCP handshake never completes. uv.exe sits next to python.exe in the venv's Scripts folder: call that file directly."""
    here = os.path.dirname(os.path.abspath(sys.executable))
    for name in (("uv.exe", "uv") if os.name == "nt" else ("uv",)):
        path = os.path.join(here, name)
        if os.path.isfile(path):
            return [path]
    found = shutil.which("uv")
    if found:
        return [found]
    raise PcError("uv is not installed next to Jarvis's Python (venv\\Scripts\\uv.exe). Run .\\setup.ps1 again.")


def default_command() -> list:
    """How to start Windows-MCP. PC_MCP_COMMAND in .env wins (also used by the tests to start a fake server)."""
    if config.PC_MCP_COMMAND:
        return shlex.split(config.PC_MCP_COMMAND, posix=os.name != "nt")
    # `uv tool run` downloads Windows-MCP into uv's own cache once and keeps it away from Jarvis's packages
    # (it needs a different Python and heavy Windows-only dependencies). setup.ps1 installs uv and warms the cache.
    if (py := helper_python()) is not None:
        return [py, "-m", "windows_mcp", "serve"]  # no `uv` and no console-script launcher in between: nothing can open a console window
    return uv_command() + ["tool", "run", f"windows-mcp=={config.PC_MCP_VERSION}", "serve"]


_PY = {}


def helper_python(run=None):
    """Path of the python.exe inside uv's windows-mcp environment, or None (then `uv.exe tool run` starts it instead).
    Starting that python directly (the mcp library gives it CREATE_NO_WINDOW) means no console is ever created, so Windows Terminal
    as the default terminal has nothing to open. Windows only; windows hiding by class is NOT used for this."""
    if os.name != "nt" and run is None:
        return None
    if "py" in _PY:
        return _PY["py"]
    import subprocess
    run = run or (lambda cmd: subprocess.run(cmd, capture_output=True, text=True, timeout=60, creationflags=NO_WINDOW,
                                             stdin=subprocess.DEVNULL))
    path = None
    try:
        done = run(uv_command() + ["tool", "run", "--from", f"windows-mcp=={config.PC_MCP_VERSION}", "python", "-c", "import sys;print(sys.executable)"])
        lines = [x.strip() for x in (done.stdout or "").splitlines() if x.strip()]
        if done.returncode == 0 and lines and os.path.isabs(lines[-1]):
            path = lines[-1]
        else:  # the reason goes to the log: it used to be thrown away, and the broken path was used without a word
            print(f"(PC helper: could not find uv's Python (exit {done.returncode}): {(done.stderr or '').strip()[-200:]}. Using uv.exe tool run.)")
    except PcError:
        raise  # no uv.exe at all: nothing to fall back to
    except Exception as err:  # noqa: BLE001
        print(f"(PC helper: could not find uv's Python: {type(err).__name__}: {str(err)[:150]}. Using uv.exe tool run.)")
    _PY["py"] = path
    return path


def _connection_lost(err) -> bool:
    """True when the error means the helper process ended (as opposed to a refusal from a working helper)."""
    text = f"{type(err).__name__} {err}".lower()
    return any(w in text for w in ("connection closed", "closedresource", "brokenresource", "endofstream", "broken pipe"))


class McpClient:
    """One server process, one background thread that owns its asyncio loop. call() is a normal blocking function."""

    def __init__(self, command=None, env=None):
        self._command = command  # worked out at start(): finding uv's Python takes seconds and must not block creating the client
        self.handshake_timeout = config.PC_HANDSHAKE_TIMEOUT
        self.command = list(command or [])
        self.env = env
        self.tool_names = []
        self._loop = None
        self._thread = None
        self._session = None
        self._ready = threading.Event()
        self._stop = None
        self._start_error = None
        self._lock = threading.Lock()  # one tool at a time: the mouse and keyboard are shared
        self._broken = False  # a call saw "connection closed"
        self._was_up = False  # True once the helper has run: a later stop is a crash, not a failed first start
        self.auto_restarts = 0  # automatic restarts since the last successful call (limit 1: never a restart loop)
        self.last_image = None  # bytes of the screenshot the last call returned (memory only, never written to disk)

    # ----- lifecycle -----
    def start(self, timeout=None) -> None:
        with self._lock:
            if self._session is not None:
                return
            self._ready.clear()
            if self._command is None:
                self.command = default_command()
            self._broken = False
            self._start_error = None
            self._thread = threading.Thread(target=self._run, name="pc-mcp", daemon=True)
            self._thread.start()
            # first start can download Windows-MCP (about 100 MB), so this wait is long
            if timeout:  # a caller that waits longer (the first download in CI) gets the same longer handshake
                self.handshake_timeout = max(self.handshake_timeout, timeout)
            if not self._ready.wait(timeout or config.PC_START_TIMEOUT):
                self.close()
                raise PcError("The PC control server took too long to start.")
            if self._start_error:
                raise PcError(f"The PC control server could not start: {self._start_error}")

    def _run(self):
        loop = self._loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(self._main())
        except BaseException as err:  # noqa: BLE001 - reported to the caller through start()
            self._start_error = self._start_error or f"{type(err).__name__}: {str(err)[:200]}"
        finally:
            self._session = None
            self._ready.set()
            self._shutdown_loop(loop)

    @staticmethod
    def _shutdown_loop(loop):
        """Finish what is left on the loop, then close it. WHY: closing a loop that is still running raised "Cannot close a running event loop"."""
        try:
            if not loop.is_running():
                pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
                for t in pending:
                    t.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                loop.run_until_complete(loop.shutdown_asyncgens())
        except Exception:  # noqa: BLE001 - cleaning up must never hide the real error
            pass
        finally:
            if not loop.is_running() and not loop.is_closed():
                loop.close()

    async def _main(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        env = dict(os.environ)
        env["ANONYMIZED_TELEMETRY"] = "false"  # Windows-MCP sends usage statistics unless told not to
        env.update(self.env or {})
        params = StdioServerParameters(command=self.command[0], args=self.command[1:], env=env)
        self._stop = asyncio.Event()
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            try:  # the handshake: a helper that is alive but silent must not hang Jarvis for minutes
                await asyncio.wait_for(session.initialize(), self.handshake_timeout)
                self.tool_names = [t.name for t in (await asyncio.wait_for(session.list_tools(), self.handshake_timeout)).tools]
            except (TimeoutError, asyncio.TimeoutError):
                self._start_error = (f"the helper did not answer the MCP handshake within {self.handshake_timeout:.0f} s "
                                     f"(command: {' '.join(self.command)[:150]})")
                print(f"(PC helper: {self._start_error})")
                return
            self._session = session
            self._was_up = True
            winhide.hide_helper_console()  # a console window must not stay on your screen
            self._ready.set()
            await self._stop.wait()

    def close(self) -> None:
        loop, stop = self._loop, self._stop
        if loop is not None and stop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(stop.set)
            except RuntimeError:
                pass
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(5)
        self._session = None

    # ----- calls -----
    def call(self, name: str, arguments: dict = None, timeout: float = None) -> str:
        """Run one server tool and return its text. Raises PcError on any failure.
        If the helper DIED (not a timeout, not a refusal), it is restarted ONCE automatically. A look is then repeated; an action
        (click, type...) is not, because it may already have happened: the error says so and the next step looks at the screen first."""
        try:
            return self._call_once(name, arguments, timeout)
        except PcError as err:
            if not self._died() or self.auto_restarts >= 1:
                raise
            self.auto_restarts += 1
            print(f"(PC helper stopped, restarting it once: {err})")
            self.close()
            self._thread = None
            self.start()  # raises PcError if it cannot come back
            if name in READ_ONLY_TOOLS:
                return self._call_once(name, arguments, timeout)
            raise PcError("The PC helper had stopped and I restarted it. I am not sure that last step happened, so look at the screen again before going on.") from None

    def _alive(self, wait=2.0) -> bool:
        """True when the helper answers a tiny request (the tool list) within `wait` seconds."""
        if self._session is None or self._loop is None:
            return False
        try:
            asyncio.run_coroutine_threadsafe(self._session.list_tools(), self._loop).result(wait)
            return True
        except Exception:  # noqa: BLE001 - any failure means we cannot talk to it
            return False

    def _died(self):
        """The helper ran before and its thread has ended (it crashed or was killed)."""
        if not self._was_up:
            return False
        if self._broken:
            return True
        if self._thread is not None:
            self._thread.join(1.0)  # the failure can arrive a moment before the thread notices
            return not self._thread.is_alive()
        return self._session is None

    def _call_once(self, name, arguments, timeout):
        if self._session is None:
            self.start()
        if self._session is None:
            raise PcError("The PC control server is not running.")
        if self.tool_names and name not in self.tool_names:
            raise PcError(f"The PC control server has no tool called {name}.")
        timeout = timeout or config.PC_STEP_TIMEOUT
        if self._was_up and not self._alive():
            # WHY: closing the helper's black window kills it, and a call to a dead helper just hangs until the timeout (25-100 s).
            self._broken = True
            raise PcError("connection closed: the PC helper is not running")
        with self._lock:
            self.last_image = None
            future = asyncio.run_coroutine_threadsafe(self._session.call_tool(name, arguments or {}), self._loop)
            try:
                result = future.result(timeout)
            except TimeoutError:
                future.cancel()
                if not self._alive():
                    self._broken = True  # it did not answer because it is gone: call() restarts it
                    raise PcError(f"{name} got no answer: the PC helper is not running.") from None
                raise PcError(f"{name} took longer than {int(timeout)} seconds.") from None
            except Exception as err:
                if _connection_lost(err):
                    self._broken = True  # the helper process is gone; the reader thread may not have noticed yet
                raise PcError(f"{name} failed: {str(err)[:200]}") from None
        text = "\n".join(c.text for c in result.content if getattr(c, "type", "") == "text")
        for c in result.content:  # Snapshot(use_vision=True) adds the screenshot as an image part
            if getattr(c, "type", "") == "image":
                try:
                    import base64
                    self.last_image = base64.b64decode(c.data)
                except Exception:
                    self.last_image = None
        if result.isError:
            raise PcError(text[:300] or f"{name} reported an error.")
        self.auto_restarts = 0  # it works again: the next crash may be restarted too
        return text


RETRY_WAITS = (5.0, 10.0, 20.0, 30.0, 60.0)  # seconds between start tries; the last one repeats


def warm_up(sleep=time.sleep) -> threading.Thread:
    """Start the helper on a background thread (Jarvis does not wait for it) and keep trying until it is up: just after the PC
    is switched on it can take longer than the handshake allows. A failure is printed, never raised."""
    def go():
        began, tries = time.perf_counter(), 0
        while True:
            try:
                client().start()
                print(f"(PC helper ready in {time.perf_counter() - began:.1f} s)")
                return
            except Exception as err:  # noqa: BLE001 - tried again below; a real use also reports the reason
                wait = RETRY_WAITS[min(tries, len(RETRY_WAITS) - 1)]
                if tries < len(RETRY_WAITS):  # then quietly: one line a minute would fill the log
                    print(f"(PC helper did not start: {err}. Trying again in {wait:.0f} s.)")
                tries += 1
                sleep(wait)
    thread = threading.Thread(target=go, name="pc-warmup", daemon=True)
    thread.start()
    return thread


_client = None
_client_lock = threading.Lock()


def client() -> McpClient:
    """The shared client (created on first use). Tests replace it with install()."""
    global _client
    with _client_lock:
        if _client is None:
            _client = McpClient()
            atexit.register(_client.close)
        return _client


def running() -> bool:
    """Is the helper already started? (Reading ahead must never start it.)"""
    return _client is not None and getattr(_client, "_session", True) is not None


def install(new_client) -> None:
    global _client
    _client = new_client
