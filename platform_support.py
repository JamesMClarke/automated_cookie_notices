"""
OS detection and executable lookup shared by the scanners.

Browser and NVDA paths are resolved in this order:
  1. An environment variable (CHROME_PATH, BRAVE_PATH, NVDA_PATH), if set.
  2. The standard install locations for the current OS.
  3. For browsers on Linux, executables on PATH (google-chrome, brave-browser, ...).

Lookups happen when a browser is launched, not at import, so a missing Brave
install does not stop a Chrome-only run.
"""

import os
import shutil
import sys
from pathlib import Path

if sys.platform == "win32":
    PLATFORM = "windows"
elif sys.platform == "darwin":
    PLATFORM = "macos"
else:
    PLATFORM = "linux"

IS_WINDOWS = PLATFORM == "windows"

# NVDA and the trancoCapture addon only exist on Windows.
NVDA_SUPPORTED = IS_WINDOWS

# npm installs Lighthouse as a .cmd shim on Windows.
LIGHTHOUSE_CMD = "lighthouse.cmd" if IS_WINDOWS else "lighthouse"


def _windows_dirs() -> list[str]:
    """Program Files, Program Files (x86) and LocalAppData, as set on this machine."""
    dirs = []
    for var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        value = os.environ.get(var)
        if value and value not in dirs:
            dirs.append(value)
    return dirs or [r"C:\Program Files", r"C:\Program Files (x86)"]


def _browser_candidates(browser: str) -> list[str]:
    if browser == "chrome":
        if IS_WINDOWS:
            return [str(Path(d) / "Google/Chrome/Application/chrome.exe") for d in _windows_dirs()]
        if PLATFORM == "macos":
            app = "Google Chrome.app/Contents/MacOS/Google Chrome"
            return [f"/Applications/{app}", str(Path.home() / "Applications" / app)]
        names = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"]
    elif browser == "brave":
        if IS_WINDOWS:
            return [str(Path(d) / "BraveSoftware/Brave-Browser/Application/brave.exe") for d in _windows_dirs()]
        if PLATFORM == "macos":
            app = "Brave Browser.app/Contents/MacOS/Brave Browser"
            return [f"/Applications/{app}", str(Path.home() / "Applications" / app)]
        names = ["brave-browser", "brave-browser-stable", "brave"]
    else:
        raise ValueError(f"Unknown browser: {browser!r}")

    # Linux: anything on PATH, then the usual absolute locations.
    found = [p for p in (shutil.which(n) for n in names) if p]
    return found + [f"/usr/bin/{n}" for n in names] + ["/snap/bin/" + names[0]]


def find_browser(browser: str) -> str:
    """Return the executable path for "chrome" or "brave" on this OS.

    Raises FileNotFoundError listing every location checked.
    """
    env_var = f"{browser.upper()}_PATH"
    override = os.environ.get(env_var)
    if override:
        if Path(override).is_file():
            return override
        raise FileNotFoundError(f"{env_var} is set to {override!r}, but no file exists there.")

    candidates = _browser_candidates(browser)
    for path in candidates:
        if Path(path).is_file():
            return path
    checked = "\n".join(f"  {p}" for p in dict.fromkeys(candidates))
    raise FileNotFoundError(
        f"{browser.title()} not found on {PLATFORM}. Checked:\n{checked}\n"
        f"Set {env_var} to the browser executable to use a different location."
    )


def find_nvda() -> str | None:
    """Return the NVDA executable path, or None if not on Windows or not installed."""
    if not NVDA_SUPPORTED:
        return None
    override = os.environ.get("NVDA_PATH")
    if override:
        return override if Path(override).is_file() else None
    for d in _windows_dirs():
        path = Path(d) / "NVDA" / "nvda.exe"
        if path.is_file():
            return str(path)
    return None


def resolve_nvda_flag(requested: bool) -> bool:
    """Turn NVDA capture off, with a notice, where it cannot run."""
    if requested and not NVDA_SUPPORTED:
        print(f"[*] NVDA transcripts need Windows; skipping NVDA on {PLATFORM}.")
        return False
    return requested
