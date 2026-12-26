"""Windows only: a test mode that starts helpers and a window leaves nothing behind, whether it ends, is killed, or a helper is stuck.
What must live on (the background Jarvis) does."""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import psutil  # noqa: E402

BODY = '''
import json, subprocess, sys, time
from jarvis import testmode
sleep = [sys.executable, "-c", "import time; time.sleep(120)"]
nested = [sys.executable, "-c", "import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(121)']); time.sleep(120)"]
window = [sys.executable, "-m", "jarvis.practicewindow", "left open"]
pids = {"helper": subprocess.Popen(sleep).pid, "nested": subprocess.Popen(nested).pid, "window": subprocess.Popen(window).pid,
        "outside": testmode.start_outside(sleep).pid}
time.sleep(4)
import psutil
pids["all"] = [p.pid for p in psutil.Process().children(recursive=True)]
open(r"OUT", "w").write(json.dumps(pids))
time.sleep(WAIT)
'''


def alive(pids):
    return [p for p in pids if psutil.pid_exists(p) and psutil.Process(p).status() != psutil.STATUS_ZOMBIE]


def run(kill):
    folder = Path(tempfile.mkdtemp())
    out, mode = folder / "pids.json", ROOT / "jarvis" / "_smoke_mode.py"
    mode.write_text(BODY.replace("OUT", str(out)).replace("WAIT", "60" if kill else "0"), encoding="utf-8")
    try:
        test = subprocess.Popen([sys.executable, "-m", "jarvis.testmode", "_smoke_mode"], cwd=ROOT)
        end = time.time() + 40
        while time.time() < end and not (out.exists() and out.stat().st_size):
            time.sleep(0.2)
        pids = json.loads(out.read_text())
        if kill:  # like closing the PowerShell window
            for p in [*psutil.Process(test.pid).children(), psutil.Process(test.pid)]:
                if p.pid == test.pid or "jarvis.testmode" in " ".join(p.cmdline()):
                    p.kill()
        test.wait(timeout=40)
        time.sleep(2)
        outside = psutil.Process(pids["outside"])
        keep = {outside.pid, *(p.pid for p in outside.children(recursive=True))}
        left = alive(set(pids["all"]) - keep)
        lives = outside.is_running()
        for p in [*outside.children(recursive=True), outside]:
            p.kill()
        print(f"{'killed' if kill else 'ended'}: {len(pids['all'])} programs started, still there: {left}, background one lives on: {lives}")
        return not left and lives and len(pids["all"]) >= 4
    finally:
        mode.unlink()


if __name__ == "__main__":
    if os.name != "nt":
        sys.exit("Windows only")
    results = [run(False), run(True)]
    sys.exit(0 if all(results) else 1)
