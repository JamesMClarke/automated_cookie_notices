"""
Navigation with www. / plain-HTTP fallbacks.

Tranco lists bare domains, and load_urls() turns them into https://<domain>.
Some sites only resolve under www., and some only serve over plain HTTP, so a
single HTTPS-to-apex attempt misses them. goto_with_fallback() tries, in order:

    https://<host>        (the URL as given)
    https://www.<host>    (or with www. removed, if the URL already had it)
    http://<host>
    http://www.<host>

It only moves on to the next candidate when navigation itself throws (DNS not
resolved, TLS error, connection refused/reset, timeout). An HTTP response of
any status, including 4xx/5xx, means the server answered, so it is returned
as-is rather than retried: a 403 from bot protection is not fixed by
switching to HTTP. A tab crash or OOM also stops the fallback chain.
"""

from collections.abc import Callable
from urllib.parse import urlsplit, urlunsplit

from playwright.async_api import Page, Response

_CRASH_MARKERS = ("out of memory", "err_out_of_memory", "page crashed", "target closed", "page closed")


def candidate_urls(url: str) -> list[str]:
    """Return the URL followed by its www. and plain-HTTP variants, deduplicated."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if not host or parts.scheme not in ("http", "https"):
        return [url]

    netloc = parts.netloc
    if host.startswith("www."):
        alt_netloc = netloc.replace(host, host[len("www.") :], 1)
    else:
        alt_netloc = netloc.replace(host, "www." + host, 1)

    variants = [
        (parts.scheme, netloc),
        (parts.scheme, alt_netloc),
        ("http", netloc),
        ("http", alt_netloc),
    ]
    seen: list[str] = []
    for scheme, nl in variants:
        candidate = urlunsplit((scheme, nl, parts.path, parts.query, parts.fragment))
        if candidate not in seen:
            seen.append(candidate)
    return seen


async def _settle(page: Page) -> None:
    """Let a failed attempt's chrome-error:// page finish loading.

    Chrome commits its error page shortly after page.goto() raises. A goto()
    started before that is aborted with "interrupted by another navigation".
    Starting yet another navigation (e.g. about:blank) only moves the race, so
    wait for the pending load to complete instead.
    """
    try:
        await page.wait_for_load_state("load", timeout=5_000)
    except Exception:
        pass


async def _goto(page: Page, url: str, timeout_ms: int) -> Response | None:
    """page.goto(), retried up to twice if a stray navigation interrupts it."""
    for attempt in range(3):
        try:
            return await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        except Exception as e:
            if "interrupted by another navigation" not in str(e) or attempt == 2:
                raise
            await _settle(page)
    return None  # unreachable


async def goto_with_fallback(
    page: Page,
    url: str,
    timeout_ms: int,
    on_retry: Callable[[], None] | None = None,
) -> tuple[Response | None, str, str | None, list[dict]]:
    """
    Navigate page to url, falling back to www. / http:// variants on failure.

    Returns (response, nav_url, nav_error, attempts):
      response  - Playwright Response of the successful navigation, else None
      nav_url   - the candidate URL that succeeded (or the original url on failure)
      nav_error - first line of the original URL's error if every candidate failed, else None
      attempts  - [{"url": ..., "error": ... or None}, ...] for logging

    on_retry is called before each fallback attempt, so callers can discard
    network-log entries left over from the failed attempt.
    """
    candidates = candidate_urls(url)
    attempts: list[dict] = []
    first_error: str | None = None

    for i, candidate in enumerate(candidates):
        if i > 0:
            print(f"       [*] {attempts[-1]['error']} — retrying as {candidate}")
            await _settle(page)
            if on_retry is not None:
                on_retry()
        try:
            response = await _goto(page, candidate, timeout_ms)
            attempts.append({"url": candidate, "error": None})
            if i > 0:
                print(f"       [+] Fallback succeeded: {candidate}")
            return response, candidate, None, attempts
        except Exception as e:
            err = str(e).splitlines()[0]
            attempts.append({"url": candidate, "error": err})
            if first_error is None:
                first_error = err
            if any(m in err.lower() for m in _CRASH_MARKERS):
                break

    if len(attempts) > 1:
        print(f"       [*] {attempts[-1]['error']} — no fallbacks left")
    return None, url, first_error, attempts
