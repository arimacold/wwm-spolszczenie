"""Rzeczy specyficzne dla Windows: gdzie leży aplikacja, autostart i pojedyncze uruchomienie."""
from __future__ import annotations

import ctypes
import hashlib
import os
import subprocess
import sys
from pathlib import Path

from . import logs
from .updates import MARKER

EXE_NAME = "WWM-Spolszczenie.exe"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "WWM-Spolszczenie"
BACKGROUND_ARG = "--w-tle"
APP_MUTEX = "WWMSpolszczenieInstalator"   # tej nazwy pilnuje deinstalator (installer.iss)


def is_compiled() -> bool:
    return "__compiled__" in globals()


def app_dir() -> Path:
    """Folder pliku EXE. Pytamy Windows – `__compiled__.containing_dir` w modułach pakietu wskazuje inne miejsce."""
    if is_compiled() and os.name == "nt":
        buffer = ctypes.create_unicode_buffer(32768)
        if ctypes.WinDLL("kernel32").GetModuleFileNameW(None, buffer, len(buffer)):
            return Path(buffer.value).parent
    return Path(sys.argv[0]).resolve().parent


def app_data() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".config")
    return Path(base) / "WWM-Spolszczenie"


def is_installed() -> bool:
    return is_compiled() and (app_dir() / MARKER).is_file()


# ------------------------------------------------------------------- autostart
def autostart_command() -> str:
    return f'"{app_dir() / EXE_NAME}" {BACKGROUND_ARG}'


def autostart_enabled() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return str(winreg.QueryValueEx(key, RUN_VALUE)[0]) == autostart_command()
    except (ImportError, OSError):
        return False


def set_autostart(enabled: bool) -> bool:
    try:
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, autostart_command())
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE)
                except FileNotFoundError:
                    pass
        return True
    except (ImportError, OSError) as error:
        logs.get().warning("Autostart: nie udało się zapisać ustawienia (%s)", error)
        return False


# ----------------------------------------------------------- jedno uruchomienie
class SingleInstance:
    """Jedna kopia z danego folderu. Drugie uruchomienie prosi pierwsze o pokazanie okna i kończy pracę."""

    def __init__(self, folder: Path = None):
        self.first = True
        self._event = self._kernel = None
        self._handles: list = []
        if os.name != "nt":
            return
        key = hashlib.sha256(str(folder or app_dir()).casefold().encode("utf-8")).hexdigest()[:16]
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateMutexW.restype = kernel.CreateEventW.restype = ctypes.c_void_p
        kernel.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
        kernel.CreateEventW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_wchar_p)
        kernel.SetEvent.argtypes = kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
        kernel.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
        self._kernel = kernel
        if is_installed():     # przenośna kopia nie może blokować deinstalacji
            self._handles.append(kernel.CreateMutexW(None, False, APP_MUTEX))
        ctypes.set_last_error(0)
        self._handles.append(kernel.CreateMutexW(None, False, f"{APP_MUTEX}-{key}"))
        self.first = ctypes.get_last_error() != 183       # ERROR_ALREADY_EXISTS
        self._event = kernel.CreateEventW(None, False, False, f"{APP_MUTEX}-{key}-pokaz")
        self._handles.append(self._event)

    def ask_first_to_show(self) -> None:
        if self._event:
            self._kernel.SetEvent(self._event)

    def show_requested(self) -> bool:
        return bool(self._event) and self._kernel.WaitForSingleObject(self._event, 0) == 0

    def close(self) -> None:
        for handle in self._handles:
            if handle:
                self._kernel.CloseHandle(handle)
        self._handles, self._event = [], None


def run_setup(setup: Path) -> None:
    """Uruchamia instalator aktualizacji niezależnie od nas – zaraz potem aplikacja się zamyka."""
    subprocess.Popen([str(setup), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/RELAUNCH"],
                     creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
                     | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0), close_fds=True)


def show_in_explorer(path: Path) -> None:
    if os.name == "nt":
        subprocess.Popen(["explorer.exe", "/select,", str(path)])


def downloads_dir() -> Path:
    folder = Path.home() / "Downloads"
    return folder if folder.is_dir() else Path.home()
