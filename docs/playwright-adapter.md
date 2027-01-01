# Playwright adapter

Upstream `playwright==1.66.1` drives Chromium; the adapter adds lifecycle and the
kernel boundary, nothing else.

## Lifecycle

One browser per action: launch, context, page, act, screenshot, close. On a 16 GB
machine an idle browser is a cost with no benefit, and a fresh context per action
means no cookie or storage carry-over between tasks.

## Actions exposed to the kernel

| Tool | Risk | Side effect | Notes |
|---|---|---|---|
| `browser.extract` | medium | read | navigate, wait for a selector, read its text, screenshot |

More primitives exist on `BrowserSession` (`click`, `fill`, `goto`, `screenshot`)
for later phases, but only registered tools can be reached from a workflow.

Since `8fe4926` the browser surface is six tools registered by `build_runtime`:
`browser.session`, `browser.act`, `browser.forms_submit`, `browser.tabs`,
`browser.download` and `browser.screenshot`. `docs/capability-completion-report.md`
is where that surface is documented.

## Boundaries

- Only `http` and `https` are navigable; `file:`, `javascript:` and others are
  refused before the browser is touched.
- Page text is untrusted input: the tool is tagged `untrusted_output`, so reading
  a page taints the task and forces approval on any later write, send or spend.
- Screenshots are stored as content-addressed artifacts and re-verified, so a
  "screenshot exists" claim is checkable.
- The browser is headless by default (`ST_BROWSER_HEADLESS=true`).

## Evidence

`tests/test_browser.py` runs a real Chromium against a page served by the test
harness and asserts the extracted text, the title, the HTTP status and that the
screenshot is a PNG. The acceptance run does the same through the kernel, and the
screenshot artifact hash is verified afterwards.
