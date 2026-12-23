import os, subprocess, sys, tempfile, time
sys.path.insert(0, os.getcwd()); sys.path.insert(0, os.path.join(os.getcwd(), "tests"))
import muscle_experiment as m
from jarvis import uia, winfocus, sight
proc = None
for i in range(4):
    proc = m.reset_notepad(proc)
    hwnd = winfocus.front()
    print("front:", repr(sight.foreground_title()), "windows:", m.windows(), flush=True)
    d = tempfile.mkdtemp(); s = os.path.join(d, "u.ps1"); open(s, "w").write(uia._SCRIPT)
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", s, "-Ask", "textarea", "-Handle", str(hwnd)], capture_output=True, text=True, timeout=40)
    print("rc", r.returncode, "out", r.stdout[:300], "err", r.stderr[:600], flush=True)
proc.kill()
