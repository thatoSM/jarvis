"""Windows CI: the REAL Windows-MCP helper must start and finish the MCP handshake when Jarvis runs under pythonw.exe
(autostart does this): no console, so print() goes nowhere. The old start `pythonw -m uv` gave uv.exe a console of its own,
and the handshake never completed. Run this file with pythonw.exe: it writes the outcome to the file named in argv[1]."""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

out = sys.argv[1]
result = {"pythonw": os.path.basename(sys.executable).lower() == "pythonw.exe", "ok": False}
began = time.perf_counter()
try:
    from jarvis import pcmcp
    client = pcmcp.McpClient()
    client.start(timeout=600)  # a first start may download Windows-MCP
    result["command"] = client.command
    result["tools"] = sorted(client.tool_names)
    result["ok"] = "Snapshot" in client.tool_names
    client.close()
except BaseException as err:  # noqa: BLE001 - written to the file, there is no console to show it
    result["error"] = f"{type(err).__name__}: {err}"
result["seconds"] = round(time.perf_counter() - began, 1)
with open(out, "w", encoding="utf-8") as f:
    json.dump(result, f)
