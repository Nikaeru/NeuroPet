"""Win32 metadata adapter. No capture, application text or interaction with other windows."""

from __future__ import annotations

import ctypes as c
import os
import sys
from ctypes import wintypes as w
from functools import lru_cache

from .ledges import Window


@lru_cache(maxsize=1)
def _api():
    user = c.WinDLL("user32", use_last_error=True)
    dwm = c.WinDLL("dwmapi")
    callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    for fn, result, *args in (
        (user.EnumWindows, w.BOOL, callback, w.LPARAM),
        (user.IsWindowVisible, w.BOOL, w.HWND),
        (user.IsIconic, w.BOOL, w.HWND),
        (user.GetWindowThreadProcessId, w.DWORD, w.HWND, c.POINTER(w.DWORD)),
        (user.GetClassNameW, c.c_int, w.HWND, w.LPWSTR, c.c_int),
        (user.GetWindowLongW, w.LONG, w.HWND, c.c_int),
        (user.GetWindowRect, w.BOOL, w.HWND, c.POINTER(w.RECT)),
        (user.SetThreadDpiAwarenessContext, w.HANDLE, w.HANDLE),
        (dwm.DwmGetWindowAttribute, w.LONG, w.HWND, w.DWORD, c.c_void_p, w.DWORD),
    ):
        fn.restype = result
        fn.argtypes = args
    return user, dwm, callback


def windows(panel: int = 0) -> list[Window]:
    if sys.platform != "win32":
        return []
    user, dwm, callback = _api()
    result = []
    own = os.getpid()
    pid, cloaked, rect = w.DWORD(), w.DWORD(), w.RECT()
    name = c.create_unicode_buffer(256)
    shell = {
        "Progman",
        "WorkerW",
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "DV2ControlHost",
        "Windows.UI.Core.CoreWindow",
    }

    @callback
    def visit(hwnd, _):
        if not user.IsWindowVisible(hwnd) or user.IsIconic(hwnd):
            return True
        if not user.GetWindowThreadProcessId(hwnd, c.byref(pid)) or (pid.value == own and hwnd != panel):
            return True
        if dwm.DwmGetWindowAttribute(hwnd, 14, c.byref(cloaked), c.sizeof(cloaked)) == 0 and cloaked.value:
            return True
        if not user.GetClassNameW(hwnd, name, len(name)) or name.value in shell:
            return True
        style = user.GetWindowLongW(hwnd, -16)
        ex = user.GetWindowLongW(hwnd, -20)
        if style & 0x40000000:  # child
            return True
        usable = hwnd != panel and not (
            ex & (0x20 | 0x80 | 0x08000000) or name.value in {"#32768", "tooltips_class32"}
        )
        if dwm.DwmGetWindowAttribute(hwnd, 9, c.byref(rect), c.sizeof(rect)) != 0:
            if not user.GetWindowRect(hwnd, c.byref(rect)):
                return True
        if rect.right > rect.left and rect.bottom > rect.top:
            result.append(Window(hwnd, rect.left, rect.top, rect.right, rect.bottom, usable))
        return True

    previous = user.SetThreadDpiAwarenessContext(-4)
    try:
        c.set_last_error(0)
        if not user.EnumWindows(visit, 0) and c.get_last_error():
            raise c.WinError(c.get_last_error())
    finally:
        if previous:
            user.SetThreadDpiAwarenessContext(previous)
    return result
