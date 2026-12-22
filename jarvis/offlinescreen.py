"""Reading the screen with no internet: window text from Windows first, Windows' own OCR second. Never guesses.

The OCR needs the picture as a file for a moment: it is written to a temporary file and deleted straight away."""
import os
import subprocess
import sys
import tempfile

from . import config, sight
from .winproc import NO_WINDOW

PREFIX = "I read this offline, so check names and numbers: "
UNSURE = "I cannot read your screen clearly enough offline, so I will not guess."
MAX_WORDS = 60
_OCR = r'''param([string]$p)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime]
$a=([System.WindowsRuntimeSystemExtensions].GetMethods()|?{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'})[0]
function Wait($op,$t){$m=$a.MakeGenericMethod($t);$x=$m.Invoke($null,@($op));$x.Wait(-1)|Out-Null;$x.Result}
$f=Wait ([Windows.Storage.StorageFile]::GetFileFromPathAsync($p)) ([Windows.Storage.StorageFile])
$s=Wait ($f.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$d=Wait ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) ([Windows.Graphics.Imaging.BitmapDecoder])
$b=Wait ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$r=Wait ([Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages().RecognizeAsync($b)) ([Windows.Media.Ocr.OcrResult])
$r.Lines|%{$_.Text}
'''


def ui_text():
    """Names of what Windows says is on screen (needs the PC helper; works offline)."""
    if not config.PC_CONTROL:
        return ""
    from .tools import pc
    if pc.look_again():
        return ""
    front = sight.foreground_title()
    return "\n".join(e[3] for e in pc._elements if e[3].strip() and (not front or not e[5] or e[5] in front or front in e[5]))


def ocr_text():
    if sys.platform != "win32":
        return ""
    from . import screenread
    jpeg, _size, _cropped = screenread.prepare(screenread._grab_local())
    return ocr_jpeg(jpeg)


def ocr_jpeg(jpeg):
    """The words in one picture, read by Windows itself. "" when it cannot."""
    with tempfile.TemporaryDirectory() as folder:
        picture, script = os.path.join(folder, "screen.jpg"), os.path.join(folder, "ocr.ps1")
        with open(picture, "wb") as f:
            f.write(jpeg)
        with open(script, "w", encoding="utf-8") as f:
            f.write(_OCR)
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script, picture],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, creationflags=NO_WINDOW)
        except (OSError, subprocess.SubprocessError):
            return ""
    if out.returncode != 0:
        print(f"(Windows OCR failed: {out.stderr.strip()[:200]})")
        return ""
    return out.stdout


def readable(text):
    """Enough real words to be worth saying (not a handful of icon names or OCR rubble)."""
    words = text.split()
    good = [w for w in words if len(w) > 1 and sum(c.isalnum() for c in w) >= 0.7 * len(w)]
    return len(good) >= 5 and len(good) >= 0.6 * len(words)


def read(ui=None, ocr=None, title=None):
    """The spoken answer, or None when this machine cannot read the screen at all (the caller says its usual refusal)."""
    if ui is None and ocr is None and sys.platform != "win32":
        return None
    why = sight.is_sensitive((title or sight.foreground_title)())
    if why:
        return f"I did not look: {why}."
    for source in (ui or ui_text, ocr or ocr_text):
        try:
            text = source() or ""
        except Exception as err:
            print(f"(offline screen reading failed: {err})")
            continue
        if readable(text):
            words = " ".join(text.split()).split()
            return PREFIX + " ".join(words[:MAX_WORDS]) + (" ... and more." if len(words) > MAX_WORDS else "")
    return UNSURE
