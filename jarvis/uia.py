"""Asks Windows itself (UI Automation) about the window in front: browser tabs, the Calculator's display, the box that
has the cursor. Off Windows, and under tests, every question answers None ("I cannot tell")."""
import json
import os
import subprocess
import sys
import tempfile

from . import config
from .winproc import NO_WINDOW

_SCRIPT = r'''
param([string]$Ask, [long]$Handle = 0, [int]$Index = -1)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$A = [System.Windows.Automation.AutomationElement]
function Find($from, $property, $value) {
  $from.FindAll([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition($property, $value)))
}
if ($Ask -eq 'focused') {
  $e = $A::FocusedElement
  $text = ''
  $p = $null
  if ($e.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern, [ref]$p)) { $text = $p.DocumentRange.GetText(5000) }
  elseif ($e.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$p)) { $text = $p.Current.Value }
  ConvertTo-Json -Compress @{ password = [bool]$e.Current.IsPassword; name = "$($e.Current.Name)"; text = "$text" }
  exit 0
}
$window = $A::FromHandle([IntPtr]$Handle)
if ($Ask -eq 'textarea') {
  # the editor on screen (a hidden tab's editor is off screen): put the cursor in it and read it
  foreach ($type in @([System.Windows.Automation.ControlType]::Document, [System.Windows.Automation.ControlType]::Edit)) {
    foreach ($e in (Find $window $A::ControlTypeProperty $type)) {
      if ($e.Current.IsOffscreen -or -not $e.Current.IsKeyboardFocusable) { continue }
      $e.SetFocus()
      $text = ''
      $p = $null
      if ($e.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern, [ref]$p)) { $text = $p.DocumentRange.GetText(20000) }
      elseif ($e.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$p)) { $text = $p.Current.Value }
      ConvertTo-Json -Compress @{ name = "$($e.Current.Name)"; text = "$text" }
      exit 0
    }
  }
  exit 0
}
if ($Ask -eq 'page') {
  # the web page itself: the first Document under the browser window
  $doc = $window.FindFirst([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, [System.Windows.Automation.ControlType]::Document)))
  $p = $null
  if ($doc -and $doc.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern, [ref]$p)) { ConvertTo-Json -Compress @{ text = "$($p.DocumentRange.GetText(100000))" } }
  exit 0
}
if ($Ask -eq 'display') {
  $found = Find $window $A::AutomationIdProperty 'CalculatorResults'
  if ($found.Count) { ConvertTo-Json -Compress @{ display = "$($found[0].Current.Name)" } }
  exit 0
}
# the browser's own tab strip only: a "tab" drawn inside a web page sits under a Document and is left alone
$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
$tabs = @()
foreach ($t in (Find $window $A::ControlTypeProperty ([System.Windows.Automation.ControlType]::TabItem))) {
  $up = $walker.GetParent($t)
  while ($up -and $up.Current.ControlType -ne [System.Windows.Automation.ControlType]::Document) { $up = $walker.GetParent($up) }
  if (-not $up) { $tabs += $t }
}
if ($Ask -eq 'tabs') { ConvertTo-Json -Compress @{ tabs = @($tabs | ForEach-Object { "$($_.Current.Name)" }) } }
elseif ($Ask -eq 'select' -and $Index -ge 0 -and $Index -lt $tabs.Count) {
  $tabs[$Index].GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select()
  ConvertTo-Json -Compress @{ selected = $true }
}
'''


def _ask(ask: str, handle=0, index=-1, timeout=15):
    """The script's answer as a dict, or None."""
    if sys.platform != "win32" or config.UNDER_TEST:
        return None
    with tempfile.TemporaryDirectory() as folder:
        script = os.path.join(folder, "uia.ps1")
        with open(script, "w", encoding="utf-8") as f:
            f.write(_SCRIPT)
        try:
            run = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script, "-Ask", ask,
                                  "-Handle", str(int(handle or 0)), "-Index", str(index)],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, creationflags=NO_WINDOW)
            return json.loads(run.stdout.strip().splitlines()[-1])
        except (OSError, subprocess.SubprocessError, ValueError, IndexError):
            return None


def tabs(handle):
    """Names of the browser window's tabs, left to right. None when Windows could not say."""
    found = _ask("tabs", handle)
    if found is None:
        return None
    names = found.get("tabs") or []
    return [names] if isinstance(names, str) else [str(n) for n in names]


def select_tab(handle, index: int) -> bool:
    return bool((_ask("select", handle, index) or {}).get("selected"))


def display(handle):
    """What the Calculator shows ("42"), or None."""
    name = (_ask("display", handle) or {}).get("display")
    return None if name is None else name.replace("Display is", "").strip()


def page_text(handle):
    """All the text of the web page in the browser window, or None."""
    return (_ask("page", handle) or {}).get("text")


def text_area(handle):
    """Put the cursor in the window's text area. {"name": str, "text": str} of it, or None."""
    return _ask("textarea", handle)


def focused():
    """{"password": bool, "name": str, "text": str} of the box with the cursor, or None."""
    return _ask("focused")
