"""
Module 3 - Automated Visualizer Tester
======================================

Opens each visualizer URL in a real headless Chromium (Playwright) and reports
what a user would actually hit:

* HTTP status and navigation timing
* uncaught JavaScript exceptions
* console errors
* failed network requests (404 assets, blocked CDN calls, CORS)
* broken <img> elements (naturalWidth === 0)
* whether a WebGL canvas actually rendered
* a screenshot for the QA report

If Playwright or its browser binary is unavailable the module degrades to a
pure-HTTP health check so the pipeline never crashes in a locked-down
environment.
"""

from __future__ import annotations

import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Iterable
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

from config import DEFAULT_SETTINGS, QASettings, RUNS_DIR
from .models import UrlCheck

SCREENSHOT_DIR = RUNS_DIR / "screenshots"
SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)

_GHOST = re.compile(
    r"(cannot get|not found|404|application error|internal server error|uncaught|"
    r"this site can.t be reached|webgl not supported)",
    re.IGNORECASE,
)


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def check_urls(
    urls: Iterable[str],
    settings: QASettings = DEFAULT_SETTINGS,
    base_dir: str | Path | None = None,
) -> list[UrlCheck]:
    ordered: list[str] = []
    for url in urls:
        url = (url or "").strip()
        if url and url not in ordered:
            ordered.append(url)
    ordered = ordered[: settings.max_urls]
    if not ordered:
        return []

    try:
        import playwright.sync_api  # noqa: F401
        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(
                _check_many_playwright, ordered, settings, base_dir
            ).result()
    except Exception as exc:  # noqa: BLE001 - must never break the audit
        fallback = [_check_http(u, settings, base_dir) for u in ordered]
        for item in fallback:
            item.notes.append(f"Playwright unavailable ({type(exc).__name__}); HTTP-only check.")
        return fallback


def summarise(checks: list[UrlCheck]) -> dict:
    return {
        "tested": len(checks),
        "healthy": sum(1 for c in checks if c.ok),
        "failed": sum(1 for c in checks if not c.ok),
        "console_errors": sum(len(c.console_errors) for c in checks),
        "failed_requests": sum(len(c.failed_requests) for c in checks),
        "broken_images": sum(len(c.broken_images) for c in checks),
        "avg_load_ms": int(sum(c.load_ms for c in checks) / max(1, len(checks))),
        "screenshots": sum(1 for c in checks if c.screenshot),
        "engine": checks[0].mode if checks else "n/a",
    }


# --------------------------------------------------------------------------- #
# Playwright path
# --------------------------------------------------------------------------- #
def _check_many_playwright(
    urls: list[str], settings: QASettings, base_dir: str | Path | None
) -> list[UrlCheck]:
    from playwright.sync_api import sync_playwright

    results: list[UrlCheck] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=settings.headless,
            args=[
                "--use-gl=angle",
                "--use-angle=swiftshader",
                "--enable-unsafe-swiftshader",
                "--ignore-gpu-blocklist",
                "--disable-dev-shm-usage",
            ],
        )
        try:
            for url in urls:
                results.append(_check_one_playwright(browser, url, settings, base_dir))
        finally:
            browser.close()
    return results


def _check_one_playwright(
    browser, url: str, settings: QASettings, base_dir: str | Path | None
) -> UrlCheck:
    target = _normalise_url(url, base_dir)
    check = UrlCheck(url=url, mode="playwright")
    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[dict] = []
    bad_responses: list[dict] = []

    context = browser.new_context(
        viewport={"width": 1440, "height": 900},
        ignore_https_errors=True,
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/125.0 Safari/537.36 TilesviewQA/1.0"
        ),
    )
    page = context.new_page()

    page.on("console", lambda msg: console_errors.append(f"{msg.type}: {msg.text}")
            if msg.type == "error" else None)
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on("requestfailed", lambda req: failed_requests.append(
        {"url": req.url, "failure": (req.failure or "unknown")}))
    page.on("response", lambda resp: bad_responses.append(
        {"url": resp.url, "status": resp.status}) if resp.status >= 400 else None)

    started = time.perf_counter()
    try:
        response = page.goto(target, wait_until="domcontentloaded",
                             timeout=settings.nav_timeout_ms)
        check.status = response.status if response else None
        check.load_ms = int((time.perf_counter() - started) * 1000)
        page.wait_for_timeout(settings.settle_ms)
        check.notes.append(f"Measured after DOM ready; waited {settings.settle_ms} ms for the 3D layer.")

        probe = page.evaluate(
            """() => {
                const broken = [];
                for (const img of document.images) {
                    if (img.complete && img.naturalWidth === 0) {
                        broken.push(img.currentSrc || img.src || '(inline)');
                    }
                }
                let webgl = false;
                try {
                    const c = document.createElement('canvas');
                    webgl = !!(c.getContext('webgl2') || c.getContext('webgl'));
                } catch (e) { webgl = false; }
                return {
                    broken,
                    canvasCount: document.querySelectorAll('canvas').length,
                    webgl,
                    title: document.title,
                    textLength: document.body ? document.body.innerText.trim().length : 0
                };
            }"""
        )
        check.broken_images = probe.get("broken", [])
        check.canvas_count = int(probe.get("canvasCount", 0))
        check.webgl = bool(probe.get("webgl"))
        check.title = (probe.get("title") or "").strip()

        if probe.get("textLength", 0) < 15 and check.canvas_count == 0:
            check.notes.append("Page rendered almost no content (blank page).")

        shot = SCREENSHOT_DIR / f"{_slug(url)}.png"
        try:
            page.screenshot(path=str(shot), full_page=False)
            check.screenshot = str(shot)
        except Exception:
            pass

    except Exception as exc:  # noqa: BLE001 - navigation/timeout/crash
        check.error = f"{type(exc).__name__}: {str(exc).splitlines()[0][:180]}"
        check.load_ms = int((time.perf_counter() - started) * 1000)
    finally:
        context.close()

    check.console_errors = console_errors[:20]
    check.page_errors = page_errors[:20]
    check.failed_requests = (failed_requests + bad_responses)[:25]

    if check.canvas_count == 0 and not check.error:
        check.notes.append("No <canvas> element found - 3D/AR layer may not have mounted.")

    check.ok = (
        not check.error
        and (check.status is None or check.status < 400)
        and not check.page_errors
        and not check.console_errors
        and not check.failed_requests
        and not check.broken_images
    )
    return check


# --------------------------------------------------------------------------- #
# HTTP-only fallback
# --------------------------------------------------------------------------- #
def _check_http(
    url: str, settings: QASettings, base_dir: str | Path | None = None
) -> UrlCheck:
    check = UrlCheck(url=url, mode="http")
    started = time.perf_counter()
    try:
        target = _normalise_url(url, base_dir)
        if target.startswith("file://"):
            parsed = urlparse(target)
            path = Path(url2pathname(unquote(parsed.path)))
            body = path.read_bytes()
            status = 200
            content_type = "text/html"
        else:
            req = urllib.request.Request(
                target, headers={"User-Agent": "TilesviewQA/1.0"})
            with urllib.request.urlopen(req, timeout=settings.nav_timeout_ms / 1000) as resp:
                status = resp.status
                content_type = resp.headers.get("content-type", "")
                body = resp.read(2_000_000)

        check.status = status
        check.load_ms = int((time.perf_counter() - started) * 1000)
        text = body.decode("utf-8", errors="ignore")
        check.title = _extract_title(text)
        check.canvas_count = len(re.findall(r"<canvas", text, re.IGNORECASE))

        for match in _GHOST.finditer(text):
            check.console_errors.append(f"error signature in HTML: '{match.group(0)}'")
            break

        if "text/html" not in content_type and not target.startswith("file://"):
            check.notes.append(f"Unexpected content-type: {content_type or 'unknown'}")

        if check.canvas_count == 0 and len(text) < 200:
            check.notes.append("Response body is nearly empty.")

    except urllib.error.HTTPError as exc:
        check.status = exc.code
        check.error = f"HTTP {exc.code} {exc.reason}"
    except Exception as exc:  # noqa: BLE001
        check.error = f"{type(exc).__name__}: {str(exc)[:160]}"
    finally:
        check.load_ms = int((time.perf_counter() - started) * 1000)

    check.ok = (
        not check.error
        and (check.status is None or check.status < 400)
        and not check.console_errors
    )
    return check


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _normalise_url(url: str, base_dir: str | Path | None = None) -> str:
    if url.lower().startswith(("http://", "https://", "file://")):
        return url
    path = Path(url)
    if not path.is_absolute():
        path = Path(base_dir) / url if base_dir else Path.cwd() / url
    return path.resolve().as_uri()


def _slug(url: str) -> str:
    base = re.sub(r"[^a-zA-Z0-9]+", "-", url.split("://")[-1])[:60].strip("-")
    return f"{base or 'page'}-{abs(hash(url)) % 10000:04d}"


def _extract_title(html: str) -> str:
    match = re.search(r"<title[^>]*>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
    return re.sub(r"\s+", " ", match.group(1)).strip()[:120] if match else ""


def health_label(check: UrlCheck) -> str:
    if check.error:
        return "unreachable"
    if check.ok:
        return "healthy"
    return "degraded"
