# Cookie Notices Automation

Automation and analysis code for *Large-scale Evaluation of Website Cookie
Notices against Privacy and Accessibility Frameworks* — a study of cookie
notices across 3,000 Tranco-ranked websites (1k each from the top, middle,
and bottom popularity tiers), measuring UK GDPR/PECR compliance, tracker
activity, and screen-reader accessibility.

For each site the crawler drives Chrome and Brave via Playwright across
three interaction flows — pre-interaction, post-accept, and post-reject —
detecting and classifying the cookie notice (building on BannerClick's
detection vocabulary — Rasaii et al., *Exploring the Cookieverse*, PAM
2023), and capturing screenshots, HTML, network traffic,
cookies/storage, Lighthouse and WAVE accessibility audits, and (via a
custom NVDA add-on) a screen-reader transcript of the pre-interaction page.
Everything is stored in SQLite for later analysis.

## Setup

```
conda env create -f ENV.yml
conda activate cookie_notices_automation
playwright install chrome
npm install -g lighthouse
```

Also required:

- `wave.min.js` (download from https://wave.webaim.org) placed next to
  `chrome_scan.py` / `brave_scan.py`.
- Go (see `postProcessor/go.mod` for version) if you're building/running
  `postProcessor`.
- The NVDA add-on in `nvda_addon/` (Windows + NVDA only) if you want
  screen-reader transcripts — see `nvda_capture.py` for the IPC protocol it
  talks over.

### Browsers and operating systems

The scanners run on Windows, macOS and Linux and find Chrome and Brave
automatically (`platform_support.py`). They check, in order:

1. The `CHROME_PATH` / `BRAVE_PATH` environment variable, if set.
2. The standard install locations for the OS: Program Files and LocalAppData
   on Windows, `/Applications` and `~/Applications` on macOS, and executables on
   `PATH` (`google-chrome`, `chromium`, `brave-browser`, ...) on Linux.

The browser is looked up once at startup, and the scan header prints which
executable and OS are in use. If the browser can't be found, the scan stops
with a list of every location checked. A missing Brave doesn't affect
Chrome-only runs.

NVDA is Windows-only. `--nvda` is ignored, with a notice, on macOS and Linux.
NVDA is looked up in Program Files; set `NVDA_PATH` to use a different
install.

## Running a scan

```
python scan.py sites.csv results.db          # Chrome + Brave, combined DB
python chrome_scan.py sites.csv results.db   # Chrome only
python brave_scan.py sites.csv results.db    # Brave only
```

`scan.py` deletes an existing database and artifacts directory at the given
paths before it starts, unless `--resume` is passed. `--resume` skips
URL/device runs that are already in the database.

### Accessibility captures

WAVE, Lighthouse and NVDA are **off by default**. Turn them on all at once or
individually:

```
python scan.py sites.csv results.db --accessibility        # WAVE + Lighthouse + NVDA
python scan.py sites.csv results.db --lighthouse --wave    # pick individually
```

The old `--no-wave` / `--no-lighthouse` / `--no-nvda` flags are still
accepted, so existing commands keep working, but they no longer have any
effect.

### Desktop and mobile

Scans emulate a desktop browser (1920×969 viewport) by default. To emulate a
phone, use `--device`:

```
python scan.py sites.csv results.db --device mobile
python scan.py sites.csv results.db --device both          # every URL on desktop and mobile
python scan.py sites.csv results.db --device mobile --mobile-device "Galaxy S9+"
```

Mobile runs use one of Playwright's built-in device profiles, which sets the
viewport, user agent, pixel density, touch input and mobile rendering
(`devices.py`). The default profile is `Pixel 7`. It's an Android phone
because both scanners run Chromium-based browsers, and an iPhone profile would
send a Safari user agent from a Chromium engine, a mismatch sites can detect.

- Each URL/device run is its own database row, tagged in the `device` column
  (`desktop` or `mobile`). Mobile artifact folders end in `_mobile`.
- Lighthouse uses `custom-config.mjs` for desktop and
  `custom-config-mobile.mjs` (matching the Pixel 7) for mobile.
- NVDA is skipped for mobile runs: a desktop screen reader on an emulated
  phone page doesn't reflect mobile screen-reader use.
- With `--device both`, Chrome scans each URL on desktop then mobile. Brave
  scans every URL on desktop, then every URL on mobile.

This is emulation, not a real phone. Sites that check device details more
deeply can still tell, and Brave's mobile app may block differently from
desktop Brave with a phone viewport.

On phone-sized viewports (under 768px wide) the notice position is classified
differently. Almost every notice spans the full width of a phone, so instead of
splitting full-width notices into top/bottom, mobile uses edge attachment
(bottom sheet → `bottom_overlay`, top bar → `top_overlay`), then the notice's
vertical centre (floating card → `middle_overlay`). A notice covering at least
85% of the screen is `overall`. Mobile `corner_overlay` is limited to small
notices under 60% of the screen width.

### Navigation fallbacks

URLs from the Tranco CSV become `https://<domain>`. If that fails to load
(DNS not resolved, TLS error, connection failure or timeout), the scanner
retries, in order (`navigation.py`):

```
https://<domain> → https://www.<domain> → http://<domain> → http://www.<domain>
```

If the URL already starts with `www.`, the fallback tries it without `www.`
instead.

- Any HTTP response, including 4xx/5xx, counts as a load and is not retried.
  A tab crash also stops the retries.
- The URL that loaded is saved in the `nav_url` column. `url` stays as the
  original input, so `nav_url != url` marks sites reached through a fallback.
- If every attempt fails, `page_error` records the original URL's error, so
  error categories stay comparable with earlier crawls.
- In Chrome, the post-accept and post-reject sessions, Lighthouse and NVDA
  reuse `nav_url` rather than retrying.
- A site that is down costs up to four navigation timeouts before it's
  recorded as an error.

Both browsers launch with Chromium's HTTPS-First / HTTPS-Upgrades features
disabled. Otherwise Chrome switches the `http://` fallbacks back to https, and
the warning page it shows when that fails is reported as
`ERR_BLOCKED_BY_CLIENT`. Brave's own Shields HTTPS upgrade may still affect
some `http://` fallbacks; this was observed but not confirmed.

Each script's module docstring has the full flag list (`--dwell`,
`--timeout`, `--no-reject`, `--debug`, etc.) and describes the output
layout under `artifacts/`.

## Reviewing & correcting classifications

```
python reviewing/review_classifications.py results.db   # generates review.html
python reviewing/mark_classified.py results.db <scan_id> <field> <value>
python reviewing/mark_verified.py results.db <scan_id> <1|0|NULL>
python reviewing/mark_reject_verified.py results.db <scan_id> <1|0|NULL>
```

## Detection benchmark

`reviewing/detection_benchmark.py` re-visits every manually reviewed site from
the earlier crawls and scores detection and classification against the
reviewed labels. Use it to check a change to `chrome_scan.py` before running a
crawl:

```
python reviewing/detection_benchmark.py run out/before.jsonl --impl saved/chrome_scan_old.py
python reviewing/detection_benchmark.py run out/after.jsonl
python reviewing/detection_benchmark.py report out/before.jsonl out/after.jsonl --confusion
```

Sites change over time, so compare runs made close together, not a single run
against the original crawl. The labels are from desktop scans, so for mobile
runs the position score isn't meaningful. The other fields are a reasonable
proxy.

## Reporting

- `reporting/generate_summary.py` — LaTeX summary report from one or more
  crawl DBs.
- `reporting/compare_results.py` — stability analysis across repeated crawls.
- `postProcessor/` — Go tool that classifies captured network requests
  against AdGuard/EasyList filter rules and the Open Cookie Database.
  Screen-reader metrics are computed for desktop scans only. They are skipped
  for a crawl with no NVDA transcripts (run without `--nvda`), and
  `metric_page_titled` is N/A (`-1`) for a crawl with no WAVE reports, so
  captures that were switched off aren't scored as failures.

## Linting

Hooks are managed with [pre-commit](https://pre-commit.com/) (ruff for
Python, gofmt/go vet for Go):

```
pre-commit install
pre-commit run --all-files   # run on demand across the whole repo
```
