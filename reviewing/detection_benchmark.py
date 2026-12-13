"""
detection_benchmark.py
======================
Measure cookie-notice detection and classification against the manually
reviewed crawls, so changes to chrome_scan.py can be checked before a crawl.

Ground truth comes from the reviewed chrome_scans rows:
  - false_positive = 1         -> no cookie notice
  - detected, manual_* set     -> the manual labels
  - detected, no manual labels -> the stored labels (reviewed and left as-is)
Undetected rows were never reviewed, so they are not part of the truth set.

Sites change over time, so compare two runs made close together (e.g. before
and after a code change) rather than a single run against the old crawl.

Usage:
    # Visit every reviewed site with the current detector, 8 at a time
    python reviewing/detection_benchmark.py run out/baseline.jsonl
    python reviewing/detection_benchmark.py run out/mobile.jsonl --device mobile
    python reviewing/detection_benchmark.py run out/x.jsonl --subset corrected --limit 50

    # Re-run only the sites listed in a previous run (e.g. its failures)
    python reviewing/detection_benchmark.py run out/retry.jsonl --sites-from out/failures.txt

    # Measure a saved copy of the detector (e.g. the version before a change)
    python reviewing/detection_benchmark.py run out/old.jsonl --impl out/chrome_scan_old.py

    # Score one or more runs against the truth set
    python reviewing/detection_benchmark.py report out/baseline.jsonl out/new.jsonl
"""

import argparse
import asyncio
import json
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import chrome_scan as cs  # noqa: E402
import devices  # noqa: E402
from navigation import goto_with_fallback  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
DEFAULT_DBS = ["top-1000.sqlite", "crawl_two.sqlite", "crawl_three.sqlite"]
FIELDS = ["position", "control_type", "emphasized_option", "has_reject", "has_settings"]


# Truth set


def load_truth(db_names: list[str]) -> list[dict]:
    rows = []
    for name in db_names:
        con = sqlite3.connect(REPO / name)
        con.row_factory = sqlite3.Row
        for r in con.execute("SELECT * FROM chrome_scans WHERE cookie_notice_detected = 1 OR false_positive = 1"):
            key = f"{Path(name).stem}:{r['id']}"
            if r["false_positive"] == 1:
                rows.append({"key": key, "url": r["url"], "notice": False, "corrected": True})
                continue
            corrected = any(r[f"manual_cookie_{f}"] is not None for f in FIELDS)
            truth = {}
            for f in FIELDS:
                manual = r[f"manual_cookie_{f}"]
                value = manual if manual is not None else r[f"cookie_{f}"]
                truth[f] = bool(value) if f.startswith("has_") else value
            rows.append({"key": key, "url": r["url"], "notice": True, "corrected": corrected, **truth})
        con.close()
    return rows


# Live run


def _launch_args() -> list[str]:
    # A fixed remote-debugging port would clash between parallel contexts.
    return [a for a in cs.LAUNCH_ARGS if not a.startswith("--remote-debugging-port")]


async def _visit(browser, p, site: dict, device: str, shots: Path, timeout: int) -> dict:
    out = {"key": site["key"], "url": site["url"], "device": device}
    ctx = await browser.new_context(bypass_csp=True, **devices.context_options(p, device))
    await ctx.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined});")
    start = time.monotonic()
    try:
        page = await ctx.new_page()
        page.set_default_timeout(15_000)
        response, nav_url, nav_error, _ = await goto_with_fallback(page, site["url"], timeout * 1000)
        out["nav_url"], out["error"] = nav_url, nav_error
        if nav_error or (response and response.status >= 400):
            out["error"] = nav_error or f"HTTP {response.status}"
            return out
        try:
            await page.wait_for_load_state("networkidle", timeout=15_000)
        except Exception:
            pass
        await page.wait_for_timeout(3000)

        lang = await asyncio.wait_for(cs.detect_page_language(page), 10)
        detected, nctx = await asyncio.wait_for(cs.detect_cookie_notice(page, lang=lang), 20)
        for _ in range(3):
            if detected:
                break
            await page.wait_for_timeout(4000)
            detected, nctx = await asyncio.wait_for(cs.detect_cookie_notice(page, lang=lang), 20)
        out["detected"] = detected
        out["in_frame"] = detected and nctx is not page
        if detected:
            cls = await asyncio.wait_for(cs.classify_cookie_notice(nctx, lang=lang), 20)
            out.update({f: cls.get(f) for f in FIELDS})
            out["bbox"] = [cls.get("bbox_x"), cls.get("bbox_y"), cls.get("bbox_width"), cls.get("bbox_height")]
            out["debug"] = cls.get("debug")
        await page.screenshot(path=str(shots / f"{site['key'].replace(':', '_')}_{device}.png"), timeout=15_000)
    except Exception as e:
        msg = (str(e).splitlines() or [type(e).__name__])[0]
        out["error"] = out.get("error") or f"exception: {msg[:200]}"
    finally:
        out["seconds"] = round(time.monotonic() - start, 1)
        try:
            await ctx.close()
        except Exception:
            pass
    return out


def _load_impl(path: str):
    """Import a saved copy of chrome_scan.py under its own module name."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("chrome_scan_impl", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def run(args) -> None:
    global cs
    from playwright.async_api import async_playwright

    if args.impl:
        cs = _load_impl(args.impl)

    sites = load_truth(args.dbs)
    if args.subset == "corrected":
        sites = [s for s in sites if s["corrected"]]
    if args.sites_from:
        wanted = {line.strip() for line in Path(args.sites_from).read_text().splitlines() if line.strip()}
        sites = [s for s in sites if s["key"] in wanted]
    if args.limit:
        sites = sites[: args.limit]

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    shots = out_path.with_suffix("") / "screenshots"
    shots.mkdir(parents=True, exist_ok=True)
    devices.mobile_device = args.mobile_device

    print(f"[*] {len(sites)} sites, device={args.device}, workers={args.workers} -> {out_path}")
    sem = asyncio.Semaphore(args.workers)
    done = 0
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=cs.resolve_chrome_path(), headless=False, args=_launch_args())
        with out_path.open("w") as fh:

            async def one(site):
                nonlocal done
                async with sem:
                    try:
                        res = await asyncio.wait_for(_visit(browser, p, site, args.device, shots, args.timeout), 150)
                    except asyncio.TimeoutError:
                        res = {"key": site["key"], "url": site["url"], "device": args.device, "error": "site timeout"}
                fh.write(json.dumps(res) + "\n")
                fh.flush()
                done += 1
                if done % 25 == 0 or done == len(sites):
                    print(f"    [{done}/{len(sites)}]")

            await asyncio.gather(*(one(s) for s in sites))
        await browser.close()


# Report


def _load(path: str) -> dict[str, dict]:
    return {r["key"]: r for r in map(json.loads, Path(path).read_text().splitlines())}


def report(args) -> None:
    truth = {s["key"]: s for s in load_truth(args.dbs)}
    runs = [(Path(p).stem, _load(p)) for p in args.runs]
    # Score only sites that loaded in every run, so runs are comparable.
    keys = sorted(set.intersection(*(set(r) for _, r in runs)) & set(truth))
    keys = [k for k in keys if all(not r[k].get("error") for _, r in runs)]
    if args.subset == "corrected":
        keys = [k for k in keys if truth[k]["corrected"]]
    print(f"Scored sites (loaded in every run): {len(keys)}\n")

    header = f"{'metric':38}" + "".join(f"{name[:18]:>20}" for name, _ in runs)
    print(header)
    print("-" * len(header))

    def row(label, fn):
        print(f"{label:38}" + "".join(f"{fn(r):>20}" for _, r in runs))

    notice = [k for k in keys if truth[k]["notice"]]
    fps = [k for k in keys if not truth[k]["notice"]]

    def pct(n, d):
        return f"{n}/{d} ({100 * n / d:.0f}%)" if d else "-"

    row("notice sites detected", lambda r: pct(sum(bool(r[k].get("detected")) for k in notice), len(notice)))
    row("false-positive sites detected (lower)", lambda r: pct(sum(bool(r[k].get("detected")) for k in fps), len(fps)))
    det = lambda r: [k for k in notice if r[k].get("detected")]  # noqa: E731
    row("detected but position=none", lambda r: pct(sum(r[k].get("position") == "none" for k in det(r)), len(det(r))))
    for f in FIELDS:
        row(
            f"{f} correct (of detected)",
            lambda r, f=f: pct(sum(r[k].get(f) == truth[k][f] for k in det(r)), len(det(r))),
        )

    if args.confusion:
        for name, r in runs:
            print(f"\n== {name}: most common errors")
            for f in FIELDS:
                c = Counter((truth[k][f], r[k].get(f)) for k in det(r) if r[k].get(f) != truth[k][f])
                print(f"  {f}: " + ", ".join(f"{t}->{g} x{n}" for (t, g), n in c.most_common(6)))

    if args.failures:
        name, r = runs[-1]
        bad = [k for k in notice if not r[k].get("detected") or any(r[k].get(f) != truth[k][f] for f in FIELDS)]
        bad += [k for k in fps if r[k].get("detected")]
        Path(args.failures).write_text("\n".join(bad) + "\n")
        print(f"\n[+] {len(bad)} failing sites from {name} written to {args.failures}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dbs", nargs="+", default=DEFAULT_DBS, help="Reviewed crawl databases (repo-relative)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="Visit sites live and record detection/classification")
    r.add_argument("out", help="Output .jsonl (screenshots go in a folder next to it)")
    r.add_argument("--device", choices=devices.DEVICES, default="desktop")
    r.add_argument("--mobile-device", default=devices.DEFAULT_MOBILE_DEVICE)
    r.add_argument("--subset", choices=["all", "corrected"], default="all")
    r.add_argument("--sites-from", help="File of site keys (db:id) to restrict the run to")
    r.add_argument("--limit", type=int)
    r.add_argument("--workers", type=int, default=8)
    r.add_argument("--timeout", type=int, default=30, help="Navigation timeout per attempt (s)")
    r.add_argument("--impl", help="Path to a saved chrome_scan.py to measure instead of the current one")

    rep = sub.add_parser("report", help="Score runs against the truth set")
    rep.add_argument("runs", nargs="+")
    rep.add_argument("--subset", choices=["all", "corrected"], default="all")
    rep.add_argument("--confusion", action="store_true", help="Show the most common errors per field")
    rep.add_argument("--failures", help="Write keys of sites the last run gets wrong to this file")

    args = parser.parse_args()
    if args.cmd == "run":
        asyncio.run(run(args))
    else:
        report(args)


if __name__ == "__main__":
    main()
