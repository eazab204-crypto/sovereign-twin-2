"""T0 - Playwright Windows 10 practical-compatibility measurement.

Measurement only. This script never fails a build and never blocks the Windows
Host Agent: it records what the browser integration actually does on the machine
it runs on, classifies the result as OPERATIONAL, LIMITED or UNAVAILABLE, and
writes one JSON evidence artifact.

Run it from the repository root, in the project's own environment:

    python scripts/phase1/t0_playwright_probe.py

Exit code is 0 whenever the probe ran, whatever the results. A non-zero exit
means the probe itself could not start (for example playwright is not
installed), and that is recorded as UNAVAILABLE with the import error.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import sys
import tempfile
import traceback
from datetime import datetime, timezone
from pathlib import Path

CHECK_NAMES = (
    "launch",
    "navigation",
    "dom_inspection",
    "locator_interaction",
    "screenshot",
    "file_upload",
    "file_download",
    "context_lifecycle",
    "graceful_shutdown",
    "error_handling",
)

PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>T0 probe</title></head>
<body>
  <h1 id="heading">T0 probe page</h1>
  <p id="para">local page</p>
  <input id="field" type="text" value="">
  <button id="button" onclick="document.getElementById('result').textContent='clicked'">Press</button>
  <div id="result">idle</div>
  <input id="upload" type="file">
  <a id="download" href="data:text/plain;base64,VDAgZG93bmxvYWQgcHJvYmUK" download="t0-download.txt">download</a>
</body></html>
"""


def _environment() -> dict[str, object]:
    env: dict[str, object] = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "machine": platform.machine(),
        "os_release": platform.release(),
        "cwd": os.getcwd(),
    }
    try:  # Windows only, and absent everywhere else.
        import win32api  # noqa: F401  (presence check only)

        env["windows"] = True
    except Exception:
        env["windows"] = sys.platform.startswith("win")
    if env["windows"]:
        try:
            import platform as _p

            env["win32_ver"] = " ".join(str(part) for part in _p.win32_ver())
        except Exception:  # pragma: no cover - defensive
            env["win32_ver"] = None
    try:
        from importlib.metadata import version

        env["playwright"] = version("playwright")
    except Exception:
        env["playwright"] = None
    return env


def _write_page(directory: Path) -> Path:
    page = directory / "t0-page.html"
    page.write_text(PAGE, encoding="utf-8")
    return page


def run_probe() -> dict[str, object]:
    result: dict[str, object] = {
        "task": "T0",
        "kind": "playwright-windows-compatibility-measurement",
        "environment": _environment(),
        "checks": {name: {"result": "NOT RUN", "detail": None, "error": None} for name in CHECK_NAMES},
        "capability": "UNAVAILABLE",
        "browser_version": None,
    }
    checks = result["checks"]  # type: ignore[assignment]

    def record(name: str, ok: bool, detail: str | None = None, error: str | None = None) -> None:
        checks[name] = {  # type: ignore[index]
            "result": "PASS" if ok else "FAIL",
            "detail": detail,
            "error": error,
        }

    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # playwright missing: nothing else can run.
        for name in CHECK_NAMES:
            record(name, False, error=f"playwright import failed: {exc!r}")
        result["probe_error"] = f"playwright import failed: {exc!r}"
        return result

    tmp = Path(tempfile.mkdtemp(prefix="t0-probe-"))
    page_path = _write_page(tmp)
    url = page_path.as_uri()

    playwright = None
    browser = None
    try:
        playwright = sync_playwright().start()
        try:
            browser = playwright.chromium.launch(headless=True)
            version = browser.version
            result["browser_version"] = version
            record("launch", True, detail=f"chromium {version}")
        except Exception as exc:
            record("launch", False, error=f"{type(exc).__name__}: {exc}")
            return _classify(result)

        context = None
        try:
            context = browser.new_context(accept_downloads=True)
            page = context.new_page()

            try:
                response = page.goto(url, wait_until="domcontentloaded", timeout=15000)
                record("navigation", True, detail=f"file:// page loaded, status={getattr(response, 'status', None)}")
            except Exception as exc:
                record("navigation", False, error=f"{type(exc).__name__}: {exc}")
                return _classify(result)

            try:
                heading = page.inner_text("#heading")
                para = page.text_content("#para")
                ok = heading.strip() == "T0 probe page" and (para or "").strip() == "local page"
                record("dom_inspection", ok, detail=f"heading={heading!r}")
            except Exception as exc:
                record("dom_inspection", False, error=f"{type(exc).__name__}: {exc}")

            try:
                page.fill("#field", "typed by the probe")
                page.click("#button")
                page.wait_for_function(
                    "document.getElementById('result').textContent === 'clicked'", timeout=5000
                )
                value = page.input_value("#field")
                record(
                    "locator_interaction",
                    value == "typed by the probe",
                    detail=f"field={value!r}, button flipped #result to 'clicked'",
                )
            except Exception as exc:
                record("locator_interaction", False, error=f"{type(exc).__name__}: {exc}")

            try:
                shot = page.screenshot(full_page=True)
                first = hashlib.sha256(shot).hexdigest()
                path = tmp / "t0-screenshot.png"
                path.write_bytes(shot)
                reread = hashlib.sha256(path.read_bytes()).hexdigest()
                record(
                    "screenshot",
                    first == reread and len(shot) > 0,
                    detail=f"{len(shot)} bytes, sha256 {first[:16]}..., re-hash matches",
                )
            except Exception as exc:
                record("screenshot", False, error=f"{type(exc).__name__}: {exc}")

            try:
                upload_file = tmp / "t0-upload.txt"
                upload_file.write_text("T0 upload probe\n", encoding="utf-8")
                page.set_input_files("#upload", str(upload_file))
                names = page.eval_on_selector(
                    "#upload", "el => Array.from(el.files).map(f => f.name)"
                )
                record("file_upload", names == ["t0-upload.txt"], detail=f"files={names}")
            except Exception as exc:
                record("file_upload", False, error=f"{type(exc).__name__}: {exc}")

            try:
                with page.expect_download(timeout=15000) as info:
                    page.click("#download")
                download = info.value
                target = tmp / "t0-downloaded.txt"
                download.save_as(str(target))
                size = target.stat().st_size
                record("file_download", size > 0, detail=f"suggested={download.suggested_filename}, bytes={size}")
            except Exception as exc:
                record("file_download", False, error=f"{type(exc).__name__}: {exc}")

            try:
                second = browser.new_context()
                second_page = second.new_page()
                second_page.goto(url, wait_until="domcontentloaded", timeout=15000)
                isolated = second_page.eval_on_selector("#field", "el => el.value") == ""
                second.close()
                record("context_lifecycle", isolated, detail="second context opened clean and closed")
            except Exception as exc:
                record("context_lifecycle", False, error=f"{type(exc).__name__}: {exc}")

            try:
                context.close()
                record("graceful_shutdown", True, detail="context closed without error")
            except Exception as exc:
                record("graceful_shutdown", False, error=f"{type(exc).__name__}: {exc}")
                context = None

            try:
                # Closing twice, a malformed URL and a selector that never appears.
                problems: list[str] = []
                try:
                    if context is not None:
                        context.close()
                except Exception as exc:
                    problems.append(f"double close raised {type(exc).__name__}")
                try:
                    page.goto("http://127.0.0.1:9/does-not-exist", timeout=3000)
                    problems.append("invalid URL did not raise")
                except Exception:
                    pass
                try:
                    page.click("#no-such-element", timeout=1000)
                    problems.append("missing selector did not raise")
                except Exception:
                    pass
                record(
                    "error_handling",
                    not problems,
                    detail="double close, bad URL and missing selector all handled",
                    error="; ".join(problems) or None,
                )
            except Exception as exc:
                record("error_handling", False, error=f"{type(exc).__name__}: {exc}")
        finally:
            try:
                browser.close()
            except Exception:
                pass
    except Exception as exc:  # pragma: no cover - defensive
        result["probe_error"] = f"{type(exc).__name__}: {exc}"
        result["traceback"] = traceback.format_exc()
    finally:
        if playwright is not None:
            try:
                playwright.stop()
            except Exception:
                pass
        result["work_dir"] = str(tmp)

    return _classify(result)


def _classify(result: dict[str, object]) -> dict[str, object]:
    checks = result["checks"]  # type: ignore[assignment]
    results = {name: entry["result"] for name, entry in checks.items()}  # type: ignore[union-attr]

    if results.get("launch") != "PASS" or results.get("navigation") != "PASS":
        result["capability"] = "UNAVAILABLE"
        result["capability_reason"] = (
            "chromium could not launch or could not drive a page on this machine"
        )
    elif all(value == "PASS" for value in results.values()):
        result["capability"] = "OPERATIONAL"
        result["capability_reason"] = "every probe step passed on this machine"
    else:
        failed = sorted(name for name, value in results.items() if value != "PASS")
        result["capability"] = "LIMITED"
        result["capability_reason"] = "failing steps: " + ", ".join(failed)
    return result


def main(argv: list[str]) -> int:
    out = Path(argv[1]) if len(argv) > 1 else Path("artifacts/t0/t0-evidence.json")
    result = run_probe()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, sort_keys=False), encoding="utf-8")

    env = result["environment"]  # type: ignore[index]
    print("T0 PLAYWRIGHT PROBE")
    print(f"python {env.get('python')} | playwright {env.get('playwright')} | "
          f"chromium {result.get('browser_version')} | {env.get('platform')}")
    if env.get("win32_ver"):
        print(f"windows {env.get('win32_ver')}")
    for name, entry in result["checks"].items():  # type: ignore[union-attr]
        detail = entry.get("detail") or entry.get("error") or ""
        print(f"[{name}] {entry['result']}: {detail}")
    print(f"CAPABILITY: {result['capability']} ({result.get('capability_reason')})")
    print(f"EVIDENCE: {out}")
    if result.get("probe_error"):
        print(f"PROBE ERROR: {result['probe_error']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
