"""Long text goes into a box through the clipboard: it arrives at once instead of one key at a time.
Your clipboard is saved first and put back right after. Windows only; elsewhere and under tests it does nothing."""
import sys
import time

from . import config

CF_UNICODETEXT = 13
# formats that are Windows handles, not memory blocks, so they cannot be copied out. Windows rebuilds a picture from CF_DIB.
_HANDLE_FORMATS = {2, 3, 9, 14, 0x80, 0x82, 0x83, 0x8E}
_REBUILT = {2: 8, 9: 8}  # CF_BITMAP and CF_PALETTE come back from CF_DIB
MAX_SAVED_BYTES = 50 * 1024 * 1024  # a bigger clipboard is left alone and the text is typed instead
NO_HISTORY = "ExcludeClipboardContentFromMonitorProcessing"  # keeps our text out of clipboard history (Win+V) and cloud sync


def ready() -> bool:
    return sys.platform == "win32" and not config.UNDER_TEST


def _api():
    import ctypes
    from ctypes import wintypes
    user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")  # own copies: these types touch nothing else
    for function, args, result in (
            (user32.OpenClipboard, [wintypes.HWND], wintypes.BOOL), (user32.EnumClipboardFormats, [wintypes.UINT], wintypes.UINT),
            (user32.GetClipboardData, [wintypes.UINT], wintypes.HANDLE), (user32.SetClipboardData, [wintypes.UINT, wintypes.HANDLE], wintypes.HANDLE),
            (user32.RegisterClipboardFormatW, [wintypes.LPCWSTR], wintypes.UINT),
            (kernel32.GlobalAlloc, [wintypes.UINT, ctypes.c_size_t], wintypes.HGLOBAL), (kernel32.GlobalLock, [wintypes.HGLOBAL], ctypes.c_void_p),
            (kernel32.GlobalUnlock, [wintypes.HGLOBAL], wintypes.BOOL), (kernel32.GlobalSize, [wintypes.HGLOBAL], ctypes.c_size_t)):
        function.argtypes, function.restype = args, result
    return ctypes, user32, kernel32


def _open(user32) -> bool:
    for _ in range(20):  # another program may be holding the clipboard for a moment
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.01)
    return False


def _put(ctypes, user32, kernel32, fmt: int, data: bytes) -> bool:
    handle = kernel32.GlobalAlloc(0x0002, max(1, len(data)))  # GMEM_MOVEABLE: the clipboard takes ownership
    pointer = handle and kernel32.GlobalLock(handle)
    if not pointer:
        return False
    ctypes.memmove(pointer, data, len(data))
    kernel32.GlobalUnlock(handle)
    return bool(user32.SetClipboardData(fmt, handle))


def save():
    """Everything on the clipboard as [(format, bytes)], or None when it cannot all be put back."""
    ctypes, user32, kernel32 = _api()
    if not _open(user32):
        return None
    try:
        saved, formats, fmt, size = [], set(), 0, 0
        while fmt := user32.EnumClipboardFormats(fmt):
            formats.add(fmt)
            if fmt in _HANDLE_FORMATS or 0x0200 <= fmt <= 0x03FF:
                continue
            handle = user32.GetClipboardData(fmt)
            length = kernel32.GlobalSize(handle) if handle else 0
            pointer = kernel32.GlobalLock(handle) if length else None
            if not pointer:
                return None
            saved.append((fmt, ctypes.string_at(pointer, length)))
            kernel32.GlobalUnlock(handle)
            size += length
            if size > MAX_SAVED_BYTES:
                return None
        lost = [f for f in formats & _HANDLE_FORMATS if _REBUILT.get(f) not in formats and not (f == 3 and 14 in formats)]
        return None if lost else saved
    finally:
        user32.CloseClipboard()


def restore(saved) -> bool:
    ctypes, user32, kernel32 = _api()
    if not _open(user32):
        return False
    try:
        user32.EmptyClipboard()
        return all([_put(ctypes, user32, kernel32, fmt, data) for fmt, data in saved])
    finally:
        user32.CloseClipboard()


def put_text(text: str) -> bool:
    ctypes, user32, kernel32 = _api()
    if not _open(user32):
        return False
    try:
        user32.EmptyClipboard()
        _put(ctypes, user32, kernel32, user32.RegisterClipboardFormatW(NO_HISTORY), b"\0")
        return _put(ctypes, user32, kernel32, CF_UNICODETEXT, text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-16-le") + b"\0\0")
    finally:
        user32.CloseClipboard()


def paste(text: str, send_ctrl_v, landed) -> bool:
    """Save the clipboard, put text on it, press Ctrl+V, wait for landed(), put the clipboard back.
    False = nothing was pasted (the clipboard could not be saved), so the caller types instead."""
    saved = save()
    if saved is None:
        return False
    try:
        if not put_text(text):
            return False
        send_ctrl_v()
        landed()  # WHY wait: restoring too early would make a slow app paste your OLD clipboard
        return True
    finally:
        if not restore(saved):
            print("(I could not put your clipboard back.)")
