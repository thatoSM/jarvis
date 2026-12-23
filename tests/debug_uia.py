import os, subprocess, sys, tempfile, time
sys.path.insert(0, os.getcwd()); sys.path.insert(0, os.path.join(os.getcwd(), "tests"))
import muscle_experiment as m
from jarvis import uia, winfocus, sight
proc = None
LIST = r"""
param([long]$Handle)
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$w = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]$Handle)
$w.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition) | ForEach-Object {
  "{0} name={1} class={2} off={3} focusable={4}" -f $_.Current.ControlType.ProgrammaticName, $_.Current.Name, $_.Current.ClassName, $_.Current.IsOffscreen, $_.Current.IsKeyboardFocusable }
"""
for i in range(2):
    proc = m.reset_notepad(proc)
    hwnd = winfocus.front()
    print("front:", repr(sight.foreground_title()), "windows:", m.windows(), flush=True)
    d = tempfile.mkdtemp(); s = os.path.join(d, "u.ps1"); open(s, "w").write(uia._SCRIPT)
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", s, "-Ask", "textarea", "-Handle", str(hwnd)], capture_output=True, text=True, timeout=40)
    print("rc", r.returncode, "out", r.stdout[:300], "err", r.stderr[:600], flush=True)
    q = os.path.join(d, "l.ps1"); open(q, "w").write(LIST)
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", q, "-Handle", str(hwnd)], capture_output=True, text=True, timeout=60)
    print("LIST", r.stdout[:1500], r.stderr[:600], flush=True)
proc.kill()
