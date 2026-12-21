"""Windows CI: start the REAL Windows-MCP server the way Jarvis does and check it still offers every tool jarvis/tools/pc.py calls.
Not a test of clicking (the CI machine has no one to click for): it catches a renamed tool or a broken install."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # run as a script: tests/ is on the path, the repo root is not

from jarvis import pcmcp
from jarvis.tools import pc

sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # the CI console is cp1252; the screen text has box-drawing characters
client = pcmcp.McpClient()
print("starting:", " ".join(client.command))
client.start(timeout=600)  # the first start downloads Windows-MCP
print("server tools:", ", ".join(sorted(client.tool_names)))
missing = set(pc.SERVER_TOOLS_USED) - set(client.tool_names)
if missing:
    sys.exit(f"FAIL: Windows-MCP no longer has these tools: {sorted(missing)}. Jarvis's pc_* tools need updating (jarvis/tools/pc.py).")
print("Wait:", client.call("Wait", {"duration": 1}))
try:  # WaitFor needs a readable desktop, so this is best effort too (it only has to exist: the missing-tool check above is the hard one)
    print("WaitFor:", client.call("WaitFor", {"condition": "element_exists", "text": "Start", "timeout": 3, "interval": 0.5}, timeout=30))
except pcmcp.PcError as err:
    print("WaitFor not usable on this machine (fine on CI):", err)
try:  # a CI runner may have no usable desktop, so looking at it is best effort
    text = client.call("Snapshot", {"use_dom": False, "use_vision": False}, timeout=90)
    print("--- Snapshot text (first 2500 characters) ---\n" + text[:2500] + "\n---")
    pc.remember_screen(text)
    if "[action:" in pc.plain_text(text) and not pc._elements:
        sys.exit("FAIL: the screen has clickable things but Jarvis's reader found none: Windows-MCP changed its text format (jarvis/tools/pc.py _ELEMENT).")
    print(f"Snapshot ok: {len(text)} characters, {len(pc._elements)} elements parsed by Jarvis's reader")
except pcmcp.PcError as err:
    print("Snapshot not available on this machine (fine on CI):", err)
client.close()
print("PC control smoke test passed")
