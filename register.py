"""
Register (or unregister) the .exo file association for this app,
under HKEY_CURRENT_USER so no admin rights are needed.

Usage:
    python register_file_assoc.py            # register
    python register_file_assoc.py --remove   # unregister
"""
from __future__ import annotations

import sys
import winreg
from pathlib import Path

# --- Resolve stable, absolute launch paths -------------------------------
PROJECT_DIR = Path(__file__).resolve().parent
ENTRY_SCRIPT = PROJECT_DIR / "main.py"

# Prefer the windowed interpreter (no console) from the project venv.
VENV_SCRIPTS = PROJECT_DIR / ".venv" / "Scripts"
PYTHONW = VENV_SCRIPTS / "pythonw.exe"
PYTHON = VENV_SCRIPTS / "python.exe"
INTERPRETER = PYTHONW if PYTHONW.is_file() else PYTHON

# Identifiers used in the registry.
PROG_ID = "ExodusViewer.exo"   # our handler name
EXT = ".exo"
APP_NAME = "Exodus Viewer"


def _command_string() -> str:
    return f'"{INTERPRETER}" "{ENTRY_SCRIPT}" "%1"'


def register() -> None:
    if not INTERPRETER.is_file():
        raise SystemExit(f"Interpreter not found: {INTERPRETER}")
    if not ENTRY_SCRIPT.is_file():
        raise SystemExit(f"Entry script not found: {ENTRY_SCRIPT}")

    # 1) Define the ProgID (the handler) and its open command.
    progid_key = rf"Software\Classes\{PROG_ID}"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, progid_key) as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, f"{APP_NAME} File")

    cmd_key = rf"{progid_key}\shell\open\command"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, cmd_key) as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, _command_string())

    # Optional: a friendly icon (uses the interpreter's icon if none given).
    icon_key = rf"{progid_key}\DefaultIcon"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, icon_key) as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, f"{INTERPRETER},0")

    # 2) Point the .exo extension at our ProgID.
    ext_key = rf"Software\Classes\{EXT}"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, ext_key) as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, PROG_ID)

    _notify_shell()
    print(f"Registered {EXT} -> {APP_NAME}")
    print(f"Command: {_command_string()}")


def unregister() -> None:
    # Delete in child-first order; ignore missing keys.
    keys = [
        rf"Software\Classes\{PROG_ID}\shell\open\command",
        rf"Software\Classes\{PROG_ID}\shell\open",
        rf"Software\Classes\{PROG_ID}\shell",
        rf"Software\Classes\{PROG_ID}\DefaultIcon",
        rf"Software\Classes\{PROG_ID}",
    ]
    for key in keys:
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
        except FileNotFoundError:
            pass

    # Remove the extension -> ProgID mapping only if it points at us.
    ext_key = rf"Software\Classes\{EXT}"
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, ext_key, 0, winreg.KEY_ALL_ACCESS
        ) as k:
            val, _ = winreg.QueryValueEx(k, "")
            if val == PROG_ID:
                winreg.DeleteValue(k, "")
    except FileNotFoundError:
        pass

    _notify_shell()
    print(f"Unregistered {EXT}")


def _notify_shell() -> None:
    """Tell Explorer to refresh associations immediately."""
    try:
        import ctypes
        SHCNE_ASSOCCHANGED = 0x08000000
        SHCNF_IDLIST = 0x0000
        ctypes.windll.shell32.SHChangeNotify(
            SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None
        )
    except Exception:
        pass


if __name__ == "__main__":
    if "--remove" in sys.argv:
        unregister()
    else:
        register()
