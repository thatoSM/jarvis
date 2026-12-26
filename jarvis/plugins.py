"""Plugins: one small Python file each in the plugins folder, with a manifest at the top.

A plugin runs only after your yes, and only with what its manifest asks for. Two checks hold it to that:
the file is read before it is ever run (imports and words it may not use), and while it runs Python's audit hook
stops any file, network or program access it did not declare. A plugin caught doing that is switched off.
This is a guard against mistakes and plain misbehaviour, NOT a sandbox: only turn on code you trust."""
import ast
import hashlib
import importlib
import json
import os
import re
import sys
import sysconfig
import threading
import zoneinfo

from . import config

FILES, INTERNET, PC = "files", "internet", "PC control"
PERMISSIONS = (FILES, INTERNET, PC)
MAX_OUTPUT = 2000

# Modules that only work things out: any plugin may import these. Everything not listed here or below is refused.
_PLAIN = {"base64", "bisect", "calendar", "collections", "dataclasses", "datetime", "decimal", "difflib", "enum", "fractions", "functools",
          "hashlib", "heapq", "html", "itertools", "json", "math", "random", "re", "statistics", "string", "textwrap", "time", "typing",
          "unicodedata", "urllib.parse", "uuid", "zoneinfo"}
_NEEDS = {**dict.fromkeys(["csv", "glob", "io", "os", "pathlib", "shutil", "sqlite3", "tempfile", "zipfile"], FILES),
          **dict.fromkeys(["ftplib", "http.client", "imaplib", "poplib", "requests", "smtplib", "socket", "ssl", "urllib.error",
                           "urllib.request"], INTERNET),
          **dict.fromkeys(["ctypes", "msvcrt", "pyautogui", "pynput", "subprocess", "webbrowser", "winreg"], PC)}
# ways round the two checks, or to your keys
_BANNED_NAMES = {"breakpoint", "compile", "delattr", "eval", "exec", "getattr", "globals", "input", "locals", "setattr", "vars"}
_BANNED_ATTRS = {"builtins", "environ", "getenv", "modules", "putenv", "sys", "unsetenv"}


class Blocked(BaseException):
    """Not an Exception, so a plugin's ordinary `except Exception` cannot swallow it."""


class Plugin:
    def __init__(self, name, what="", permissions=(), problem="", source=b""):
        self.name, self.what, self.permissions, self.problem, self.source = name, what, list(permissions), problem, source

    @property
    def digest(self):
        return hashlib.sha256(self.source).hexdigest()

    @property
    def asks(self):
        return ", ".join(self.permissions) or "no permissions"


def folder():
    return config.ROOT / "plugins"


def _approvals_path():
    return config.DATA_DIR / "plugins.json"


def _approvals() -> dict:
    try:
        found = json.loads(_approvals_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _save(approvals):
    _approvals_path().parent.mkdir(parents=True, exist_ok=True)
    _approvals_path().write_text(json.dumps(approvals, indent=1), encoding="utf-8")


def enabled(plugin) -> bool:
    # WHY the digest: a file changed after your yes is a different plugin, so it asks again
    return not plugin.problem and _approvals().get(plugin.name) == plugin.digest


def enable(plugin):
    _save({**_approvals(), plugin.name: plugin.digest})


def disable(name):
    _save({k: v for k, v in _approvals().items() if k != name})


def _needed(tree):
    """(permission -> the first thing that needs it, refusal or "") from reading the code, without running it."""
    needs = {}
    for node in ast.walk(tree):
        imports = []
        if isinstance(node, ast.Import):
            imports = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level or any(a.name == "*" or a.name.startswith("_") or a.name in _BANNED_ATTRS for a in node.names):
                return needs, "it uses an import plugins may not use"
            # "from urllib import request" means urllib.request
            imports = [f"{node.module}.{a.name}" if f"{node.module}.{a.name}" in _PLAIN | _NEEDS.keys() else node.module for a in node.names]
        elif isinstance(node, ast.Name):
            if node.id in _BANNED_NAMES or node.id.startswith("__"):
                return needs, f"it uses {node.id}, which plugins may not use"
            if node.id == "open":
                needs.setdefault(FILES, "open")
        elif isinstance(node, ast.Attribute) and (node.attr.startswith("_") or node.attr in _BANNED_ATTRS):
            return needs, f"it uses .{node.attr}, which plugins may not use"
        for module in imports:
            if module in _NEEDS:
                needs.setdefault(_NEEDS[module], module)
            elif module not in _PLAIN:
                return needs, f"it imports {module}, which plugins may not use"
    return needs, ""


def read(path) -> Plugin:
    """The manifest and the checks. Nothing in the file is run."""
    name = path.stem
    try:
        source = path.read_bytes()
        tree = ast.parse(source)
        manifest = next(ast.literal_eval(n.value) for n in tree.body
                        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "PLUGIN" for t in n.targets))
        what, permissions = str(manifest["what"]).strip(), list(manifest["permissions"])
        said = str(manifest["name"])
    except (OSError, SyntaxError, ValueError, KeyError, TypeError, StopIteration):
        return Plugin(name, problem="it has no readable PLUGIN manifest (name, what, permissions)")
    plugin = Plugin(name, what[:200], [p for p in PERMISSIONS if p in permissions], source=source)
    unknown = [str(p) for p in permissions if p not in PERMISSIONS]
    if said != name or not re.fullmatch(r"[a-z0-9_]{1,40}", name):
        plugin.problem = "its name must be the file name, in small letters, digits and _"
    elif unknown:
        plugin.problem = f"it asks for a permission that does not exist: {', '.join(unknown)[:80]}"
    elif not any(isinstance(n, ast.FunctionDef) and n.name == "run" for n in tree.body):
        plugin.problem = "it has no run(text) function"
    else:
        needs, plugin.problem = _needed(tree)
        missing = [f"{p} (for {why})" for p, why in needs.items() if p not in plugin.permissions]
        if not plugin.problem and missing:
            plugin.problem = f"it needs permission it did not declare: {', '.join(missing)}"
    return plugin


def found() -> list:
    return [read(p) for p in sorted(folder().glob("*.py")) if not p.name.startswith("_")]


def find(name):
    wanted = re.sub(r"[\s-]+", "_", (name or "").strip().lower().removesuffix(".py").removesuffix(" plugin"))
    return next((p for p in found() if p.name == wanted), None)


def listing() -> list:
    """For the app: one [name and what it does, state] row per plugin."""
    rows = [[f"{p.name}: {p.what}", f"refused: {p.problem}" if p.problem else f"{'on' if enabled(p) else 'off'}, asks for {p.asks}"]
            for p in found()]
    return rows or [["No plugins yet", "add a .py file to the plugins folder"]]


# ---------- the guard while a plugin runs ----------
_running = threading.local()
_hooked = False
_PROGRAMS = ("subprocess.", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.startfile", "os.kill", "ctypes.", "_winapi.", "winreg.",
             "webbrowser.", "os.putenv", "os.unsetenv", "os.fork")
_CHANGES = ("os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.link", "os.symlink", "os.chmod", "os.truncate", "shutil.")


def _under(path, roots):
    return any(path == r or path.startswith(r + os.sep) for r in roots)


def _real(path):
    return os.path.normcase(os.path.realpath(os.fsdecode(path)))


def _path_refusal(path, writing, permissions):
    """Why this file may not be touched, or ""."""
    if not isinstance(path, (str, bytes, os.PathLike)):
        return ""  # an already open file number
    real = _real(path)
    if not writing and _under(real, {_real(p) for p in (sysconfig.get_path("stdlib"), sysconfig.get_path("platstdlib"),
                                                        sysconfig.get_path("purelib"), *zoneinfo.TZPATH)}):
        return ""  # Python reading its own modules
    if FILES not in permissions:
        return "files"
    if os.path.basename(real).startswith(".env"):
        return "your keys (.env)"
    if _under(real, {_real(config.DATA_DIR / "plugin-data")}):
        return ""
    if _under(real, {_real(config.DATA_DIR)}):
        return "Jarvis's own data"
    if writing and _under(real, {_real(config.ROOT)}):
        return "Jarvis's own files"
    return ""


def _refusal(event, args, permissions):
    if event == "open":
        path, mode, flags = (*args, None, None)[:3]
        writing = any(c in (mode or "") for c in "wax+") or bool((flags or 0) & (os.O_WRONLY | os.O_RDWR | os.O_CREAT))
        return _path_refusal(path, writing, permissions)
    if event in ("os.listdir", "os.scandir"):
        path = args[0] if args else None
        if path is None or _real(path or ".") in {_real(p or ".") for p in sys.path}:
            return ""  # an import looking for a module
        return _path_refusal(path, False, permissions)
    if event == "sqlite3.connect":
        return _path_refusal(args[0], True, permissions)
    if event.startswith(_CHANGES):
        return next((why for a in args[:2] if (why := _path_refusal(a, True, permissions))), "")
    if event.startswith(("socket.", "urllib.", "http.client.")):
        return "" if INTERNET in permissions else "the internet"
    if event.startswith(("winreg.OpenKey", "winreg.QueryValue", "winreg.EnumValue")) and INTERNET in permissions:
        return ""  # Windows looks up the proxy settings there
    if event.startswith(_PROGRAMS):
        return "" if PC in permissions else "PC control"
    return ""


def _audit(event, args):
    state = getattr(_running, "state", None)
    if state is None or state["checking"]:
        return
    state["checking"] = True
    try:
        why = _refusal(event, args, state["permissions"])
    finally:
        state["checking"] = False
    if why:
        state["broke"] = state["broke"] or why
        raise Blocked(why)


def run(plugin, text: str):
    """(answer, "") or ("", what it tried that it may not). Errors inside the plugin are raised as RuntimeError."""
    global _hooked
    for module, permission in _NEEDS.items():  # loaded before the guard is on, so that their own start-up is not judged
        if permission in plugin.permissions:
            try:
                importlib.import_module(module)
            except ImportError:
                pass
    for module in _PLAIN:
        importlib.import_module(module)
    if not _hooked:
        sys.addaudithook(_audit)  # cannot be removed: it does nothing unless this thread is running a plugin
        _hooked = True
    code = compile(plugin.source, f"plugins/{plugin.name}.py", "exec")  # the very bytes you approved
    data = config.DATA_DIR / "plugin-data"
    data.mkdir(parents=True, exist_ok=True)
    space = {"__name__": f"plugin_{plugin.name}", "DATA_DIR": str(data)}
    state = {"permissions": plugin.permissions, "broke": "", "checking": False}
    answer, error = "", ""
    _running.state = state
    try:
        exec(code, space)
        answer = str(space["run"](text))[:MAX_OUTPUT]
    except KeyboardInterrupt:
        raise
    except BaseException as err:
        error = f"{type(err).__name__}: {str(err)[:200]}"
    finally:
        _running.state = None
    if state["broke"]:
        return "", state["broke"]
    if error:
        raise RuntimeError(error)
    return answer, ""
