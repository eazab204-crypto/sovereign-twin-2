"""Page actions, tabs and downloads on a live Playwright page.

Thin on purpose: each function performs one Playwright call and reads back what
changed, so a caller gets a receipt rather than a promise. Nothing here decides
policy, and nothing here opens a browser: sessions own that.
"""

from __future__ import annotations

from typing import Any

from ..errors import SovereignError

ACTIONS = ("click", "fill", "select", "press", "scroll")


class ActionError(SovereignError):
    """The action could not be performed, or its effect could not be read back."""

    def __init__(self, message: str, **detail: Any) -> None:
        super().__init__(message)
        self.message = message
        self.detail: dict[str, Any] = detail


def _state(page: Any, selector: str | None) -> dict:
    payload = page.evaluate(
        """(selector) => {
            const element = selector ? document.querySelector(selector) : null;
            return {
                url: location.href,
                present: selector ? !!element : null,
                value: element && "value" in element ? element.value : null,
                text: element ? (element.innerText || "").slice(0, 200) : null,
                scroll_y: Math.round(window.scrollY || 0),
            };
        }""",
        selector,
    )
    return payload or {}


def perform(page: Any, action: str, *, selector: str | None = None, value: str | None = None,
            keys: str | None = None, delta: int = 600) -> dict:
    """One action, plus the state read back around it."""
    if action not in ACTIONS:
        raise ActionError(f"unknown browser action {action!r}", action=action)
    before = _state(page, selector)
    if action == "click":
        if not selector:
            raise ActionError("click needs a selector", action=action)
        page.click(selector)
    elif action == "fill":
        if not selector:
            raise ActionError("fill needs a selector", action=action)
        page.fill(selector, value or "")
    elif action == "select":
        if not selector:
            raise ActionError("select needs a selector", action=action)
        page.select_option(selector, value or "")
    elif action == "press":
        if not keys:
            raise ActionError("press needs a key", action=action)
        if selector:
            page.press(selector, keys)
        else:
            page.keyboard.press(keys)
    elif action == "scroll":
        page.mouse.wheel(0, int(delta))
    after = _state(page, selector)
    return {
        "action": action,
        "selector": selector,
        "before": before,
        "after": after,
        "changed": {
            "url": before.get("url") != after.get("url"),
            "value": before.get("value") != after.get("value"),
            "scroll": before.get("scroll_y") != after.get("scroll_y"),
        },
    }


def tabs(context: Any, action: str, *, url: str | None = None, index: int | None = None) -> dict:
    """Open, list, switch or close a tab. The active tab is never left undefined."""
    pages = list(context.pages)
    if action == "list":
        return {"count": len(pages),
                "tabs": [{"index": position, "url": page.url} for position, page in enumerate(pages)],
                "active": pages.index(context.pages[-1]) if pages else None}
    if action == "open":
        if not url:
            raise ActionError("opening a tab needs a url", action=action)
        page = context.new_page()
        page.goto(url, wait_until="domcontentloaded")
        return {"count": len(context.pages), "url": page.url,
                "index": list(context.pages).index(page)}
    if action in ("switch", "close"):
        if index is None or index < 0 or index >= len(pages):
            raise ActionError("that tab index does not exist", action=action, index=index,
                              count=len(pages))
        page = pages[index]
        if action == "switch":
            page.bring_to_front()
            return {"active": index, "url": page.url}
        page.close()
        remaining = list(context.pages)
        if not remaining:
            raise ActionError(
                "closing that tab left no page open; open a tab before closing the last one",
                action=action,
            )
        return {"closed": index, "count": len(remaining),
                "active": len(remaining) - 1, "url": remaining[-1].url}
    raise ActionError(f"unknown tab action {action!r}", action=action)
