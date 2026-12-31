"""On Windows, exercise real HWND lifetime on an isolated, never activated desktop."""

import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 only")
def test_native_geometry():
    result = subprocess.run(
        [sys.executable, "-m", "tests.test_native_windows"],
        capture_output=True,
        text=True,
        timeout=15,
        creationflags=subprocess.CREATE_NO_WINDOW,
        cwd=Path(__file__).resolve().parents[1],
    )
    if result.returncode == 77:
        pytest.skip("This Windows session cannot create a private test desktop")
    assert result.returncode == 0, result.stderr


def check_native():
    import ctypes as c
    import uuid
    from ctypes import wintypes as w
    from unittest.mock import patch

    from neuropet import win_geometry

    u, _, _ = win_geometry._api()
    for fn, result, *args in (
        (u.CreateDesktopW, w.HANDLE, w.LPCWSTR, w.LPWSTR, c.c_void_p, w.DWORD, w.DWORD, c.c_void_p),
        (u.SetThreadDesktop, w.BOOL, w.HANDLE),
        (u.GetThreadDesktop, w.HANDLE, w.DWORD),
        (u.CloseDesktop, w.BOOL, w.HANDLE),
        (
            u.CreateWindowExW,
            w.HWND,
            w.DWORD,
            w.LPCWSTR,
            w.LPCWSTR,
            w.DWORD,
            c.c_int,
            c.c_int,
            c.c_int,
            c.c_int,
            w.HWND,
            w.HMENU,
            w.HINSTANCE,
            c.c_void_p,
        ),
        (u.DestroyWindow, w.BOOL, w.HWND),
        (u.MoveWindow, w.BOOL, w.HWND, c.c_int, c.c_int, c.c_int, c.c_int, w.BOOL),
        (u.ShowWindow, w.BOOL, w.HWND, c.c_int),
    ):
        fn.restype = result
        fn.argtypes = args
    old = u.GetThreadDesktop(c.windll.kernel32.GetCurrentThreadId())
    desktop = u.CreateDesktopW("NeuroPet-Test-" + uuid.uuid4().hex, None, None, 0, 0x1FF, None)
    if not desktop or not u.SetThreadDesktop(desktop):
        return 77
    prev = u.SetThreadDpiAwarenessContext(-4)
    hwnd = None
    try:
        # No SwitchDesktop call. This synthetic window cannot appear in the user's session.
        hwnd = u.CreateWindowExW(0, "STATIC", None, 0x90000000, 210, 310, 600, 300, None, None, None, None)
        assert hwnd
        assert all(win.handle != hwnd for win in win_geometry.windows())
        with patch.object(os, "getpid", return_value=-1):

            def current():
                return next((win for win in win_geometry.windows() if win.handle == hwnd), None)

            first = current()
            assert first and first.usable and first.left == 210 and first.top == 310, first
            assert u.MoveWindow(hwnd, 350, 240, 500, 350, False)
            moved = current()
            assert moved and (moved.left, moved.top, moved.right, moved.bottom) == (350, 240, 850, 590), (
                moved
            )
            u.ShowWindow(hwnd, 6)
            assert not current()
            u.ShowWindow(hwnd, 9)
            assert current()
            u.ShowWindow(hwnd, 0)
            assert not current()
            assert u.DestroyWindow(hwnd)
            assert not current()
            hwnd = None
    finally:
        if hwnd:
            u.DestroyWindow(hwnd)
        u.SetThreadDpiAwarenessContext(prev)
        u.SetThreadDesktop(old)
        u.CloseDesktop(desktop)
    return 0


if __name__ == "__main__":
    sys.exit(check_native())
