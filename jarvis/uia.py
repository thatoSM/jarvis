"""Asks Windows itself (UI Automation) about the window in front: browser tabs, the Calculator's display, the box that
has the cursor. Off Windows, and under tests, every question answers None ("I cannot tell")."""
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading

from . import chesspage, config
from .winproc import NO_WINDOW

_SCRIPT = r'''
param([string]$Ask, [long]$Handle = 0, [int]$Index = -1)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$A = [System.Windows.Automation.AutomationElement]
# A browser that was never asked before first answers with its whole window, "not a password", even from a password box. Asking
# wakes it up, so ask again. Still only a window after that = we cannot tell, and password is left empty.
function Focus() {
  for ($i = 0; $i -lt 5; $i++) {
    $e = $A::FocusedElement
    $kind = $e.Current.ControlType
    if ($kind -ne [System.Windows.Automation.ControlType]::Pane -and $kind -ne [System.Windows.Automation.ControlType]::Window) {
      return @{ e = $e; password = [bool]$e.Current.IsPassword }
    }
    Start-Sleep -Milliseconds 150
  }
  @{ e = $e; password = $(if ($e.Current.IsPassword) { $true } else { $null }) }
}
function Find($from, $property, $value) {
  $from.FindAll([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition($property, $value)))
}
if ($Ask -eq 'focused') {
  $found = Focus
  $e = $found.e
  $text = ''
  $p = $null
  if ($e.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern, [ref]$p)) { $text = $p.DocumentRange.GetText(5000) }
  elseif ($e.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$p)) { $text = $p.Current.Value }
  ConvertTo-Json -Compress @{ password = $found.password; name = "$($e.Current.Name)"; text = "$text" }
  exit 0
}
if ($Ask -ne 'serve') { $window = $A::FromHandle([IntPtr]$Handle) }
if ($Ask -eq 'serve') {
  # stays running: one window handle in per line, that page's text out. Starting PowerShell costs ~1 s.
  while (($line = [Console]::In.ReadLine()) -ne $null) {
    if ($line -eq 'focused') {
      $out = @{}
      try {
        $found = Focus
        $out = @{ password = $found.password; name = "$($found.e.Current.Name)" }
      } catch {}
      [Console]::Out.WriteLine((ConvertTo-Json -Compress $out))
      [Console]::Out.Flush()
      continue
    }
    $text = ''
    try {
      $window = $A::FromHandle([IntPtr][long]$line)
      $doc = $window.FindFirst([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, [System.Windows.Automation.ControlType]::Document)))
      $p = $null
      if ($doc -and $doc.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern, [ref]$p)) { $text = "$($p.DocumentRange.GetText(100000))" }
    } catch {}
    [Console]::Out.WriteLine((ConvertTo-Json -Compress @{ text = $text }))
    [Console]::Out.Flush()
  }
  exit 0
}
if ($Ask -eq 'links' -or $Ask -eq 'follow') {
  # the web page's real links: their words and their addresses, in the order the page lists them
  $doc = $window.FindFirst([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, [System.Windows.Automation.ControlType]::Document)))
  if (-not $doc) { exit 0 }
  $all = Find $doc $A::ControlTypeProperty ([System.Windows.Automation.ControlType]::Hyperlink)
  if ($Ask -eq 'follow') {
    if ($Index -ge 0 -and $Index -lt $all.Count) {
      $all[$Index].GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
      ConvertTo-Json -Compress @{ followed = $true }
    }
    exit 0
  }
  $found = @()
  for ($i = 0; $i -lt $all.Count -and $i -lt 600; $i++) {
    $p = $null
    if (-not $all[$i].TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$p)) { continue }
    $found += @{ i = $i; name = "$($all[$i].Current.Name)"; url = "$($p.Current.Value)" }
  }
  $here = ''
  $p = $null
  if ($doc.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$p)) { $here = "$($p.Current.Value)" }
  ConvertTo-Json -Compress -Depth 3 @{ url = $here; links = @($found) }
  exit 0
}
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
  if (-not $found.Count) { $found = Find $window $A::AutomationIdProperty '150' }  # the old Calculator (Windows Server, LTSC)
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
    # WHY: your Spar page's title carries the board, and tab names are shown to a model
    return [chesspage.without_board(str(n)) for n in ([names] if isinstance(names, str) else names)]


def select_tab(handle, index: int) -> bool:
    return bool((_ask("select", handle, index) or {}).get("selected"))


def display(handle):
    """What the Calculator shows ("42"), or None."""
    name = (_ask("display", handle) or {}).get("display")
    return None if name is None else name.replace("Display is", "").strip()


def page_text(handle):
    """All the text of the web page in the browser window, or None."""
    return (_ask("page", handle) or {}).get("text")


class PageReader:
    """One PowerShell kept running that reads page text fast. read() answers None when it cannot; close() ends it."""

    def __init__(self):
        self._lock = threading.Lock()
        self._run = self._folder = self._lines = None

    def _start(self):
        self._folder = tempfile.TemporaryDirectory()
        script = os.path.join(self._folder.name, "uia.ps1")
        with open(script, "w", encoding="utf-8") as f:
            f.write(_SCRIPT)
        low = NO_WINDOW | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
        self._run = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script, "-Ask", "serve"],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                     encoding="utf-8", errors="replace", creationflags=low)
        lines, out = queue.Queue(), self._run.stdout
        self._lines = lines
        threading.Thread(target=lambda: [lines.put(line) for line in out], daemon=True).start()

    def read(self, handle, timeout=5.0):
        if not handle:
            return None
        return (self._line(str(int(handle)), timeout) or {}).get("text") or None

    def focused(self, timeout=2.0):
        """{"password": bool, "name": str} of the box with the cursor, or None when Windows cannot say."""
        found = self._line("focused", timeout)
        return found if found and found.get("password") is not None else None

    def _line(self, line, timeout):
        if sys.platform != "win32" or config.UNDER_TEST:
            return None
        with self._lock:
            try:
                if self._run is None or self._run.poll() is not None:
                    self._close()
                    self._start()
                    timeout = 20.0  # the first answer waits for PowerShell to start
                self._run.stdin.write(line + "\n")
                self._run.stdin.flush()
                return json.loads(self._lines.get(timeout=timeout))
            except (OSError, ValueError, queue.Empty):
                self._close()  # a late answer must never be taken for the next question's
                return None

    def _close(self):
        run, self._run = self._run, None
        if run is not None:
            run.kill()
            run.wait()
        if self._folder is not None:
            self._folder.cleanup()
            self._folder = None

    def close(self):
        with self._lock:
            self._close()


def links(handle):
    """{"url": the page's address, "links": [{"i", "name", "url"}]} of the web page in the window, or None."""
    return _ask("links", handle, timeout=20)


def follow(handle, index: int) -> bool:
    """Press the page's own link number `index` of the last links()."""
    return bool((_ask("follow", handle, index) or {}).get("followed"))


def text_area(handle):
    """Put the cursor in the window's text area. {"name": str, "text": str} of it, or None."""
    return _ask("textarea", handle, timeout=6)


def read_text(handle, quick: str = ""):
    """The window's text for checking before a close: text_area, and when that cannot say, the text box's own window.
    With quick = the window's title, the text box's window is asked first (milliseconds, no PowerShell). Its "nothing there"
    is not taken alone when the title is marked unsaved."""
    kind, text = _edit_text(handle)
    if kind == "edit":  # the old Notepad's plain box: its own window is exact, empty included
        return {"name": "", "text": text}
    if not quick:
        text = None
    if text or (text == "" and not quick.lstrip().startswith(("*", "\u25cf", "\u2022"))):
        return {"name": "", "text": text}
    box = text_area(handle)
    if box is None and (text := _edit_text(handle)[1]) is not None:
        box = {"name": "", "text": text}
    return box


def _edit_text(handle):
    """(class, text) of the one visible Edit/RichEdit inside the window, or ("", None). In-process, no UI Automation."""
    if not handle or sys.platform != "win32" or config.UNDER_TEST:
        return "", None
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(child, _):
        name = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(child, name, 64)
        if name.value.lower() in ("edit", "richeditd2dpt", "richedit50w") and user32.IsWindowVisible(child):
            found.append((child, name.value.lower()))
        return True

    user32.EnumChildWindows(wintypes.HWND(handle), each, 0)
    if len(found) != 1:
        return "", None
    box, kind = found[0]
    send = user32.SendMessageTimeoutW  # WHY the timeout: a hung program must not hang Jarvis
    send.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, ctypes.c_void_p, wintypes.UINT, wintypes.UINT, ctypes.c_void_p]
    size = ctypes.c_size_t()
    if not send(box, 0x000E, 0, None, 2, 1000, ctypes.byref(size)):  # WM_GETTEXTLENGTH
        return "", None
    text = ctypes.create_unicode_buffer(size.value + 1)
    if not send(box, 0x000D, size.value + 1, text, 2, 1000, ctypes.byref(size)):  # WM_GETTEXT
        return "", None
    return kind, text.value


def focused():
    """{"password": bool or None when Windows cannot say, "name": str, "text": str} of the box with the cursor, or None."""
    return _ask("focused", timeout=6)
