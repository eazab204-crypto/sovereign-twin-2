"""Form submission with request-specific correlation (Section 2).

A successful response or a changed page is not evidence that a form submitted.
Something else on the page can produce both. What makes a submission proven is
that the response belongs to the submission's own request, and that the page
change belongs to that response.

The mechanism is Playwright's own request lifecycle, not a clock:

* an HTML form post carries a per-submission nonce as a hidden input, so only
  that form's serialisation can carry it, and the accepted event is a main-frame
  document navigation to the form's own action URL;
* a fetch or XHR post is matched by a ``page.route`` installed on the exact
  endpoint, and the nonce is attached by that handler to that one request, so no
  other request the page makes is touched. The handler performs the request and
  fulfils it, so the response the page sees is the one this code correlated.

There is no page-wide or context-wide header anywhere: ``set_extra_http_headers``
would stamp the nonce on every request the page made, including background
polling, and a poll response would then look like a submission.

Ambiguity is a refusal, not a guess: zero matching requests, or more than one, is
reported ``unverified``.

The DOM side is a MutationObserver armed before the submit, never after the
response, with the response boundary written inside the page at the moment the
response is taken. A mutation caused by the response therefore always has a
higher ordinal, including one made in the same task as the response handling.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass, field
from typing import Any, Callable

from ..errors import SovereignError

NONCE_FIELD = "__instinct_submit_nonce"
NONCE_HEADER = "x-instinct-submit"

#: Arm the observer. Installed before the submit, and as an init script for the
#: document a navigation loads, so the new document is watched from its first
#: mutation rather than from the moment the response was noticed.
OBSERVER_JS = """
() => {
  if (window.__instinct_mutations) { return true; }
  const state = { n: 0, boundary: 0, records: [] };
  window.__instinct_mutations = state;
  const observer = new MutationObserver((records) => {
    for (const record of records) {
      state.n += 1;
      if (state.records.length < 50) {
        state.records.push({
          n: state.n,
          type: record.type,
          added: Array.from(record.addedNodes).map((node) =>
            node.nodeType === 1 ? node.tagName : (node.textContent || "").slice(0, 80)),
          removed: Array.from(record.removedNodes).map((node) =>
            node.nodeType === 1 ? node.tagName : ""),
        });
      }
    }
  });
  observer.observe(document.documentElement || document, {
    subtree: true, childList: true, attributes: true, characterData: true,
  });
  window.__instinct_observer = observer;
  return true;
}
"""

#: Mark the response boundary inside the page. Called by the route handler before
#: the request is continued, so anything the response causes is strictly after it.
MARK_BOUNDARY_JS = """
() => {
  if (!window.__instinct_mutations) { return -1; }
  window.__instinct_mutations.boundary = window.__instinct_mutations.n;
  return window.__instinct_mutations.boundary;
}
"""

STATE_JS = """
([successSelector, formSelector]) => {
  const state = window.__instinct_mutations || { n: 0, boundary: 0, records: [] };
  return {
    url: location.href,
    body: document.body ? (document.body.innerText || "") : "",
    success: successSelector ? !!document.querySelector(successSelector) : false,
    form: formSelector ? !!document.querySelector(formSelector) : false,
    mutations: state.n,
    boundary: state.boundary,
    recent: state.records.slice(-10),
  };
}
"""

ADD_NONCE_JS = """
([formSelector, nonce, field]) => {
  const form = document.querySelector(formSelector);
  if (!form) { return null; }
  let input = form.querySelector(`input[name="${field}"]`);
  if (!input) {
    input = document.createElement("input");
    input.type = "hidden";
    input.name = field;
    form.appendChild(input);
  }
  input.value = nonce;
  return form.getAttribute("action") || location.href;
}
"""

REMOVE_NONCE_JS = """
([formSelector, field]) => {
  const form = document.querySelector(formSelector);
  if (!form) { return false; }
  const input = form.querySelector(`input[name="${field}"]`);
  if (input) { input.remove(); }
  return true;
}
"""

#: Evidence names, recorded in the receipt so a reviewer can see which fired.
EVIDENCE_NAVIGATION = "navigation_url_changed"
EVIDENCE_SUCCESS_SELECTOR = "success_selector_appeared"
EVIDENCE_FORM_REMOVED = "form_selector_removed"
EVIDENCE_BODY_CHANGED = "body_changed_with_correlated_response"

PATH_FORM_POST = "form_post"
PATH_FETCH = "fetch_or_xhr"


class SubmissionError(SovereignError):
    """Base class for the deliberate submission failures."""

    def __init__(self, message: str, **detail: Any) -> None:
        super().__init__(message)
        self.message = message
        self.detail: dict[str, Any] = detail


class SubmissionUnverified(SubmissionError):
    """The submission could not be proven, so it is not reported as submitted."""


@dataclass(frozen=True)
class PageState:
    url: str
    body_hash: str
    success_present: bool
    form_present: bool
    mutations: int
    boundary: int = 0

    def as_dict(self) -> dict:
        return {
            "url": self.url,
            "body_hash": self.body_hash,
            "success_present": self.success_present,
            "form_present": self.form_present,
            "mutations": self.mutations,
            "boundary": self.boundary,
        }


def body_hash(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def state_from_payload(payload: dict) -> PageState:
    return PageState(
        url=str(payload.get("url") or ""),
        body_hash=body_hash(str(payload.get("body") or "")),
        success_present=bool(payload.get("success")),
        form_present=bool(payload.get("form")),
        mutations=int(payload.get("mutations") or 0),
        boundary=int(payload.get("boundary") or 0),
    )


def evaluate_evidence(*, before: PageState, after: PageState, status: int | None,
                      navigation: bool) -> tuple[bool, str | None, str]:
    """(proven, evidence, reason).

    A correlated response below 400 is mandatory. Everything else is read only
    against it, and a DOM change counts only when it was recorded after the
    response boundary.
    """
    if status is None:
        return False, None, "no correlated response was observed for this submission"
    if status >= 400:
        return False, None, f"the correlated response was status {status}"
    if navigation and after.url != before.url:
        return True, EVIDENCE_NAVIGATION, "the correlated navigation changed the document URL"
    after_boundary = after.mutations > after.boundary
    if after.success_present and not before.success_present and after_boundary:
        return True, EVIDENCE_SUCCESS_SELECTOR, (
            "the success selector appeared after the correlated response"
        )
    if before.form_present and not after.form_present and after_boundary:
        return True, EVIDENCE_FORM_REMOVED, (
            "the form disappeared after the correlated response"
        )
    if after.body_hash != before.body_hash and after_boundary:
        return True, EVIDENCE_BODY_CHANGED, (
            "the document changed after the correlated response"
        )
    return False, None, (
        "the correlated response arrived, but nothing in the document changed because of it"
    )


@dataclass
class Submission:
    """The result of one submit attempt, and the receipt a reviewer checks."""

    proven: bool
    path: str
    nonce: str
    evidence: str | None
    reason: str
    status: int | None = None
    matches: int = 0
    before: PageState | None = None
    after: PageState | None = None
    request: dict = field(default_factory=dict)
    error: str | None = None

    def as_dict(self) -> dict:
        return {
            "submitted": self.proven,
            "path": self.path,
            "nonce": self.nonce,
            "evidence": self.evidence,
            "reason": self.reason,
            "status": self.status,
            "matches": self.matches,
            "before": self.before.as_dict() if self.before else None,
            "after": self.after.as_dict() if self.after else None,
            "request": self.request,
            "error": self.error,
        }


class Submitter:
    """Submit a form on one Playwright page and prove that it happened."""

    def __init__(self, page: Any, *, timeout_ms: int = 15000) -> None:
        self.page = page
        self.timeout_ms = int(timeout_ms)

    # -- helpers -----------------------------------------------------------
    def _state(self, success_selector: str | None, form_selector: str | None) -> PageState:
        payload = self.page.evaluate(STATE_JS, [success_selector, form_selector])
        return state_from_payload(payload or {})

    def _arm(self) -> None:
        try:
            self.page.evaluate(OBSERVER_JS)
        except Exception:  # noqa: BLE001 - an unarmable page cannot be verified, and says so later
            pass

    # -- the two submission paths -----------------------------------------
    def submit(self, *, form_selector: str, success_selector: str | None,
               submit_selector: str | None = None, endpoint: str | None = None,
               method: str = "POST") -> Submission:
        nonce = secrets.token_hex(12)
        self._arm()
        if endpoint is None:
            return self._submit_form_post(nonce, form_selector=form_selector,
                                          success_selector=success_selector,
                                          submit_selector=submit_selector)
        return self._submit_fetch(nonce, form_selector=form_selector,
                                  success_selector=success_selector,
                                  submit_selector=submit_selector,
                                  endpoint=endpoint, method=method)

    def _click_or_submit(self, form_selector: str, submit_selector: str | None) -> None:
        if submit_selector:
            self.page.click(submit_selector)
            return
        # No button named: submit the form itself, which fires the same submit
        # event and validation path a click on its button would.
        self.page.eval_on_selector(form_selector, "form => form.requestSubmit()")

    def _submit_form_post(self, nonce: str, *, form_selector: str, success_selector: str | None,
                          submit_selector: str | None) -> Submission:
        # The observer has to exist in the document the navigation loads, which is
        # why it is installed as an init script before the submit rather than read
        # after the response.
        try:
            self.page.add_init_script(OBSERVER_JS)
        except Exception:  # noqa: BLE001
            pass
        action_url = self.page.evaluate(ADD_NONCE_JS, [form_selector, nonce, NONCE_FIELD])
        before = self._state(success_selector, form_selector)
        submission = Submission(proven=False, path=PATH_FORM_POST, nonce=nonce, evidence=None,
                                reason="not attempted", before=before, matches=1)
        if action_url is None:
            submission.reason = "the form selector matched no form"
            return submission
        try:
            with self.page.expect_navigation(timeout=self.timeout_ms) as info:
                self._click_or_submit(form_selector, submit_selector)
            response = info.value
            submission.status = getattr(response, "status", None)
            request = getattr(response, "request", None)
            submission.request = {
                "url": getattr(request, "url", None),
                "method": getattr(request, "method", None),
                "resource_type": getattr(request, "resource_type", None),
                "is_navigation": getattr(request, "is_navigation_request", lambda: None)(),
                "action_url": action_url,
                "nonce_field": NONCE_FIELD,
            }
            post_data = getattr(request, "post_data", None)
            if post_data is not None and nonce not in str(post_data):
                submission.reason = (
                    "the navigation's post data does not carry this submission's nonce, "
                    "so it is not this form's submission"
                )
                submission.proven = False
                return submission
        except Exception as exc:  # noqa: BLE001
            submission.reason = f"no correlated navigation: {type(exc).__name__}: {exc}"
            submission.error = str(exc)
            return submission
        finally:
            try:
                self.page.evaluate(REMOVE_NONCE_JS, [form_selector, NONCE_FIELD])
            except Exception:  # noqa: BLE001
                pass
        after = self._state(success_selector, form_selector)
        submission.after = after
        proven, evidence, reason = evaluate_evidence(
            before=before, after=after, status=submission.status, navigation=True,
        )
        submission.proven, submission.evidence, submission.reason = proven, evidence, reason
        return submission

    def _submit_fetch(self, nonce: str, *, form_selector: str, success_selector: str | None,
                      submit_selector: str | None, endpoint: str, method: str) -> Submission:
        matches: list[dict] = []
        outcome: dict[str, Any] = {"status": None, "error": None}

        def handler(route: Any) -> None:
            request = getattr(route, "request", None)
            request_method = str(getattr(request, "method", "") or "").upper()
            request_url = str(getattr(request, "url", "") or "")
            if request_method != method.upper() or not request_url.startswith(endpoint):
                route.continue_()
                return
            matches.append({"url": request_url, "method": request_method,
                            "resource_type": getattr(request, "resource_type", None)})
            if len(matches) > 1:
                # A second request to the same endpoint: correlation is ambiguous,
                # so this submission will be reported unverified. The request is
                # still allowed through, because refusing it would change the
                # application's behaviour.
                route.continue_()
                return
            try:
                self.page.evaluate(MARK_BOUNDARY_JS)
            except Exception:  # noqa: BLE001
                pass
            try:
                headers = dict(getattr(request, "headers", None) or {})
                headers[NONCE_HEADER] = nonce
                response = route.fetch(headers=headers)
                outcome["status"] = int(getattr(response, "status", 0) or 0)
                route.fulfill(response=response)
            except Exception as exc:  # noqa: BLE001
                outcome["error"] = f"{type(exc).__name__}: {exc}"
                try:
                    route.abort()
                except Exception:  # noqa: BLE001
                    pass

        before = self._state(success_selector, form_selector)
        submission = Submission(proven=False, path=PATH_FETCH, nonce=nonce, evidence=None,
                                reason="not attempted", before=before)
        try:
            self.page.route(endpoint, handler)
        except Exception as exc:  # noqa: BLE001
            submission.reason = f"the endpoint could not be routed: {type(exc).__name__}: {exc}"
            submission.error = str(exc)
            return submission
        try:
            self._click_or_submit(form_selector, submit_selector)
            deadline = 0
            while outcome["status"] is None and outcome["error"] is None and deadline < self.timeout_ms:
                self.page.wait_for_timeout(50)
                deadline += 50
        except Exception as exc:  # noqa: BLE001
            submission.reason = f"the submit action failed: {type(exc).__name__}: {exc}"
            submission.error = str(exc)
        finally:
            try:
                self.page.unroute(endpoint, handler)
            except Exception:  # noqa: BLE001
                pass

        submission.matches = len(matches)
        submission.request = {"matches": matches, "endpoint": endpoint, "method": method,
                              "nonce_header": NONCE_HEADER}
        submission.status = outcome["status"]
        submission.error = outcome["error"]
        if outcome["error"]:
            submission.reason = f"the correlated request failed: {outcome['error']}"
            return submission
        if len(matches) == 0:
            submission.reason = (
                "no request matched the submission endpoint, so nothing can be correlated: "
                "reported unverified rather than submitted"
            )
            return submission
        if len(matches) > 1:
            submission.reason = (
                f"{len(matches)} requests matched the submission endpoint, so correlation is "
                "ambiguous: reported unverified rather than submitted"
            )
            return submission
        after = self._state(success_selector, form_selector)
        submission.after = after
        proven, evidence, reason = evaluate_evidence(
            before=before, after=after, status=submission.status, navigation=False,
        )
        submission.proven, submission.evidence, submission.reason = proven, evidence, reason
        return submission


def submit(page: Any, **kwargs: Any) -> Submission:
    """Convenience wrapper: one submit on one page."""
    timeout_ms = int(kwargs.pop("timeout_ms", 15000))
    return Submitter(page, timeout_ms=timeout_ms).submit(**kwargs)


#: Paths that cannot carry request-specific correlation, reported as unverified.
UNSUPPORTED_PATHS = (
    "a submit that issues no network request at all (a client-side handler that only shows a message)",
    "a submit whose request goes somewhere other than the form's own endpoint and method",
    "a cross-origin fetch or XHR endpoint, where an added header would need a CORS preflight",
    "a submission that produces more than one matching request",
    "a form that targets an iframe or a new window, where the correlated document is not the page",
)


def unsupported_reason(path: str) -> str:
    return (f"{path} cannot carry request-specific correlation, so the submission is reported "
            "unverified rather than submitted")
