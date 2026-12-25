"""Browser automation through upstream Playwright.

We do not wrap Playwright in an abstraction of our own beyond a session object:
the point of the reuse-first rule is that the engine stays upstream. What we add
is the part Playwright does not have and cannot have - the kernel decides whether
a navigation may happen, and every page it reads is marked as untrusted input.

The session is opened per action and closed immediately, because the target
machine has 16 GB and a browser that is not in use should not be holding any.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from ..errors import BrowserUnavailable as BrowserUnavailable_

ALLOWED_SCHEMES = ("http://", "https://")


def check_url(url: str) -> str:
    if not url.lower().startswith(ALLOWED_SCHEMES):
        raise BrowserUnavailable_(f"refusing to navigate to a non-http(s) URL: {url[:80]}")
    return url


@dataclass
class PageResult:
    url: str
    title: str
    status: int | None
    text: str
    screenshot: bytes | None
    duration_ms: float

    def to_dict(self) -> dict:
        return {
            "url": self.url,
            "title": self.title,
            "status": self.status,
            "text": self.text,
            "screenshot_bytes": len(self.screenshot) if self.screenshot else 0,
            "duration_ms": round(self.duration_ms, 1),
        }


class BrowserSession:
    """One Playwright browser, opened for one action, then closed."""

    def __init__(self, *, headless: bool = True, timeout_ms: int = 30000):
        self.headless = headless
        self.timeout_ms = timeout_ms
        self._playwright = None
        self._browser = None
        self._context = None
        self._page = None

    def __enter__(self) -> "BrowserSession":
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:  # pragma: no cover - dependency is pinned
            raise BrowserUnavailable_(f"playwright is not installed: {exc}") from exc
        try:
            self._playwright = sync_playwright().start()
            self._browser = self._playwright.chromium.launch(headless=self.headless)
            self._context = self._browser.new_context(viewport={"width": 1280, "height": 900})
            self._page = self._context.new_page()
            self._page.set_default_timeout(self.timeout_ms)
        except Exception as exc:  # noqa: BLE001
            self.close()
            raise BrowserUnavailable_(f"could not start chromium: {type(exc).__name__}: {exc}") from exc
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def close(self) -> None:
        for closer in (
            lambda: self._context and self._context.close(),
            lambda: self._browser and self._browser.close(),
            lambda: self._playwright and self._playwright.stop(),
        ):
            try:
                closer()
            except Exception:  # noqa: BLE001 - cleanup must not mask the real error
                pass
        self._page = self._context = self._browser = self._playwright = None

    # -- actions -----------------------------------------------------------
    def goto(self, url: str, *, wait_until: str = "domcontentloaded") -> dict:
        check_url(url)
        response = self._page.goto(url, wait_until=wait_until)
        return {"url": self._page.url, "title": self._page.title(),
                "status": response.status if response else None}

    def extract(self, selector: str) -> str:
        self._page.wait_for_selector(selector, state="attached")
        return self._page.inner_text(selector)

    def screenshot(self, *, full_page: bool = False) -> bytes:
        return self._page.screenshot(full_page=full_page)

    def click(self, selector: str) -> None:
        self._page.click(selector)

    def fill(self, selector: str, value: str) -> None:
        self._page.fill(selector, value)


def extract_page(url: str, selector: str, *, headless: bool = True,
                 timeout_ms: int = 30000, screenshot: bool = True) -> PageResult:
    """Navigate, wait for a selector, read its text, optionally screenshot."""
    started = time.monotonic()
    with BrowserSession(headless=headless, timeout_ms=timeout_ms) as session:
        meta = session.goto(url)
        text = session.extract(selector)
        image = session.screenshot() if screenshot else None
        return PageResult(
            url=meta["url"], title=meta["title"], status=meta["status"], text=text,
            screenshot=image, duration_ms=(time.monotonic() - started) * 1000,
        )
