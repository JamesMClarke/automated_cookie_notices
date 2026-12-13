"""
Desktop / mobile emulation shared by chrome_scan.py, brave_scan.py and scan.py.

Mobile runs use one of Playwright's built-in device profiles, which sets the
viewport, user agent, device pixel ratio, touch support and mobile layout
(meta viewport, overlay scrollbars) on the browser context. The default is an
Android phone because both scanners drive Chromium-based browsers: an iPhone
profile would send a Safari user agent from a Blink engine, a mismatch sites
can detect.

Each device run is stored as its own row, tagged in the `device` column
("desktop" or "mobile").
"""

import argparse
from pathlib import Path

DEVICES = ("desktop", "mobile")
DEFAULT_MOBILE_DEVICE = "Pixel 7"

# Fits a 1920x1080 screen with a 40px taskbar and the browser's own chrome.
DESKTOP_VIEWPORT = {"width": 1920, "height": 969}

_LH_CONFIGS = {
    "desktop": Path(__file__).parent / "custom-config.mjs",
    "mobile": Path(__file__).parent / "custom-config-mobile.mjs",
}

# Playwright device profile name used for mobile runs. Set from --mobile-device.
mobile_device: str = DEFAULT_MOBILE_DEVICE


def context_options(playwright, device: str) -> dict:
    """Keyword arguments for launch_persistent_context() for this device."""
    if device == "desktop":
        return {"viewport": DESKTOP_VIEWPORT}
    if device != "mobile":
        raise ValueError(f"Unknown device: {device!r}")
    try:
        profile = dict(playwright.devices[mobile_device])
    except KeyError:
        raise ValueError(
            f"Unknown Playwright device {mobile_device!r}. "
            'Run: python -c "from playwright.sync_api import sync_playwright as s; '
            'print(sorted(s().start().devices))"'
        ) from None
    profile.pop("default_browser_type", None)
    return profile


def lighthouse_config(device: str) -> Path:
    return _LH_CONFIGS[device]


def label(device: str) -> str:
    """Short tag for log lines; empty for desktop so existing output is unchanged."""
    return "" if device == "desktop" else f" ({device}: {mobile_device})"


def add_device_args(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("device emulation")
    group.add_argument(
        "--device",
        choices=[*DEVICES, "both"],
        default="desktop",
        help="Emulate a desktop browser, a mobile phone, or run each URL on both (default: desktop)",
    )
    group.add_argument(
        "--mobile-device",
        default=DEFAULT_MOBILE_DEVICE,
        metavar="NAME",
        help=f"Playwright device profile for mobile runs (default: {DEFAULT_MOBILE_DEVICE!r})",
    )


def devices_from_args(args: argparse.Namespace) -> list[str]:
    """Apply --mobile-device and return the devices to scan, in order."""
    global mobile_device
    mobile_device = args.mobile_device
    return list(DEVICES) if args.device == "both" else [args.device]
