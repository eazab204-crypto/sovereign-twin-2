"""Playwright adapter tests against a real Chromium and a controlled page."""

from __future__ import annotations

import pytest

from sovereign_twin.acceptance.local_site import LocalSite
from sovereign_twin.browser.playwright_engine import BrowserSession, check_url, extract_page
from sovereign_twin.errors import BrowserUnavailable


@pytest.mark.integration
def test_extracts_text_and_screenshots():
    with LocalSite() as site:
        page = extract_page(site.url, "#title", headless=True, timeout_ms=15000)
    assert page.text.strip() == "Sovereign Twin acceptance"
    assert page.title == "Sovereign Twin acceptance page"
    assert page.status == 200
    assert page.screenshot and page.screenshot[:4] == b"\x89PNG"


@pytest.mark.integration
def test_session_closes_cleanly():
    with LocalSite() as site:
        with BrowserSession(headless=True, timeout_ms=10000) as session:
            meta = session.goto(site.url)
            assert meta["status"] == 200
            assert "Sovereign" in session.extract("body")
    assert session._browser is None


def test_non_http_schemes_are_refused():
    for url in ("file:///etc/passwd", "javascript:alert(1)", "ftp://example.com"):
        with pytest.raises(BrowserUnavailable):
            check_url(url)
