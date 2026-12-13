"""
Command-line flags for the optional accessibility captures, shared by
chrome_scan.py, brave_scan.py and scan.py.

WAVE, Lighthouse and NVDA are off by default. Turn them on individually with
--wave / --lighthouse / --nvda, or all at once with --accessibility.

The old --no-wave / --no-lighthouse / --no-nvda flags are still accepted so
existing commands keep working, but they do nothing now that off is the default.
"""

import argparse


def add_accessibility_args(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("accessibility captures (all off by default)")
    group.add_argument(
        "--accessibility",
        action="store_true",
        help="Run all accessibility captures (same as --wave --lighthouse --nvda)",
    )
    group.add_argument("--wave", action="store_true", help="Run WAVE accessibility injection")
    group.add_argument("--lighthouse", action="store_true", help="Run Lighthouse accessibility audit")
    group.add_argument("--nvda", action="store_true", help="Capture NVDA screen reader transcripts (Windows only)")
    for legacy in ("--no-wave", "--no-lighthouse", "--no-nvda"):
        parser.add_argument(legacy, action="store_true", help=argparse.SUPPRESS)


def accessibility_flags(args: argparse.Namespace) -> dict[str, bool]:
    """Return run_wave_flag / run_lighthouse_flag / run_nvda_flag keyword arguments."""
    return {
        "run_wave_flag": args.accessibility or args.wave,
        "run_lighthouse_flag": args.accessibility or args.lighthouse,
        "run_nvda_flag": args.accessibility or args.nvda,
    }
