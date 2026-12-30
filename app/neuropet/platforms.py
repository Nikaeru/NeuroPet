"""OS-specific helpers. No window titles or display content are collected here."""

import os
import subprocess
import sys
from pathlib import Path


def resource_roots():
    if getattr(sys, "frozen", False):
        here = Path(sys.executable).resolve().parent
        yield here
        yield here.parent
        # A local build can be placed directly in dist/ or in a release subfolder.
        for folder in (here.parent, here.parent.parent):
            if folder.name == "dist" and folder.parent.name == "app":
                yield folder.parent.parent
    else:
        yield Path(__file__).resolve().parents[2]


def locked() -> bool:
    if sys.platform == "win32":
        import ctypes

        user = ctypes.windll.user32
        user.OpenInputDesktop.restype = ctypes.c_void_p
        desk = user.OpenInputDesktop(0, False, 0x0001)
        if not desk:
            return True
        try:
            name = ctypes.create_unicode_buffer(256)
            size = ctypes.c_ulong()
            ok = user.GetUserObjectInformationW(
                ctypes.c_void_p(desk), 2, name, ctypes.sizeof(name), ctypes.byref(size)
            )
            return not ok or name.value.lower() != "default"
        finally:
            user.CloseDesktop(ctypes.c_void_p(desk))
    if sys.platform.startswith("linux"):
        from PySide6.QtDBus import QDBusConnection, QDBusInterface

        for service in ("org.freedesktop.ScreenSaver", "org.gnome.ScreenSaver"):
            api = QDBusInterface(
                service, "/" + service.replace(".", "/"), service, QDBusConnection.sessionBus()
            )
            if api.isValid():
                api.setTimeout(300)
                result = api.call("GetActive").arguments()
                if result and isinstance(result[0], bool):
                    return result[0]
        return True
    return False


def idle_seconds() -> float:
    if sys.platform == "win32":
        import ctypes

        info = (ctypes.c_uint32 * 2)(8, 0)
        if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            return ((ctypes.windll.kernel32.GetTickCount() - info[1]) & 0xFFFFFFFF) / 1000
    return 0


def autostart(on: bool):
    args = [sys.executable]
    if not getattr(sys, "frozen", False):
        args = [
            str(Path(sys.executable).with_name("pythonw.exe")) if os.name == "nt" else sys.executable,
            str(Path(__file__).resolve().parents[1] / "launch.py"),
        ]
    if os.name == "nt":
        import winreg

        with winreg.CreateKey(
            winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run"
        ) as key:
            if on:
                winreg.SetValueEx(key, "NeuroPetDesktop", 0, winreg.REG_SZ, subprocess.list2cmdline(args))
            else:
                try:
                    winreg.DeleteValue(key, "NeuroPetDesktop")
                except FileNotFoundError:
                    pass
    elif sys.platform.startswith("linux"):
        path = (
            Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
            / "autostart/neuropet-desktop.desktop"
        )
        if on:
            path.parent.mkdir(parents=True, exist_ok=True)
            cmd = " ".join(
                '"' + s.replace("\\", "\\\\").replace('"', r"\"").replace("%", "%%") + '"' for s in args
            )
            path.write_text(
                "[Desktop Entry]\nType=Application\nName=NeuroPet\nExec=" + cmd + "\n", encoding="utf-8"
            )
        else:
            path.unlink(missing_ok=True)
