"""Windows CI: with Windows Terminal as the default terminal, Jarvis under pythonw.exe starts its helpers and NO console
window ever appears. Run as: python tests\windows_console_smoke.py   (it starts itself again under pythonw.exe)

A control at the end opens one console on purpose: if the watcher does not see that one, the test proves nothing and fails."""
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
from ctypes import wintypes

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CONSOLES = ("ConsoleWindowClass", "PseudoConsoleWindow", "CASCADIA_HOSTING_WINDOW_CLASS")


def consoles() -> dict:
    """{window: class} of every visible console window on the desktop."""
    user32, found = ctypes.windll.user32, {}

    def each(hwnd, _):
        name = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, name, 256)
        if name.value in CONSOLES and user32.IsWindowVisible(hwnd):
            found[hwnd] = name.value
        return True
    user32.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(each), 0)
    return found


def watch(out: str) -> None:
    from jarvis import config, pcmcp
    before, seen, stage, stop = set(consoles()), {}, ["start"], threading.Event()

    def look():
        while not stop.is_set():
            for hwnd, cls in consoles().items():
                if hwnd not in before:
                    seen.setdefault(hwnd, f"{cls} during {stage[0]}")
            time.sleep(0.05)
    threading.Thread(target=look, daemon=True).start()
    result = {"pythonw": os.path.basename(sys.executable).lower() == "pythonw.exe", "stages": []}

    def helper(label, command=None):
        stage[0] = label
        client = pcmcp.McpClient(command=command)
        client.start(timeout=600)
        client.call("Snapshot", {"use_dom": False, "use_vision": False}, 120)
        time.sleep(5)
        result["stages"].append(f"{label}: {' '.join(client.command)[:120]}")
        client.close()
    try:
        helper("helper started the usual way")
        helper("helper started through uv.exe (the fallback)", pcmcp.uv_command() + ["tool", "run", f"windows-mcp=={config.PC_MCP_VERSION}", "serve"])
        result["consoles"] = list(seen.values())
        stage[0], count = "control", len(seen)
        control = subprocess.Popen(["cmd", "/c", "ping -n 8 127.0.0.1"], creationflags=subprocess.CREATE_NEW_CONSOLE)
        control.wait(60)
        result["control"] = list(seen.values())[count:]
    except BaseException as err:  # noqa: BLE001 - written to the file, there is no console to show it
        result["error"] = f"{type(err).__name__}: {err}"
    stop.set()
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)


def main() -> int:
    if sys.argv[1:]:
        watch(sys.argv[1])
        return 0
    out = os.path.join(os.environ.get("RUNNER_TEMP", "."), "consoles.json")
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    subprocess.run([pythonw, os.path.abspath(__file__), out], timeout=900, creationflags=0x08000000)
    with open(out, encoding="utf-8") as f:
        result = json.load(f)
    print(json.dumps(result, indent=1))
    if "error" in result or not result["pythonw"]:
        print("FAILED: the run itself broke")
        return 1
    if not any("CASCADIA" in c for c in result["control"]):
        print("FAILED: the control console was not seen as a Windows Terminal window, so this run proves nothing")
        return 1
    if result["consoles"]:
        print("FAILED: a console window appeared")
        return 1
    print("PASSED: no console window appeared")
    return 0


if __name__ == "__main__":
    sys.exit(main())
