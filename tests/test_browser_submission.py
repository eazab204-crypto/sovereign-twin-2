"""Form submission correlation, against a real browser and a controlled site.

The negative cases are the point of this file. A page that polls in the
background, a page that mutates on a timer, a request that predates the submit and
a page that talks to the submission endpoint behind the submit's back are the four
ways a naive verifier reports success for something that never submitted.
"""

from __future__ import annotations

import pytest

from sovereign_twin.acceptance.form_site import FormSite
from sovereign_twin.browser.playwright_engine import BrowserSession
from sovereign_twin.browser.submission import (
    EVIDENCE_BODY_CHANGED,
    EVIDENCE_NAVIGATION,
    EVIDENCE_SUCCESS_SELECTOR,
    NONCE_HEADER,
    PageState,
    Submitter,
    body_hash,
    evaluate_evidence,
)


@pytest.fixture(scope="module")
def site():
    with FormSite() as running:
        yield running


@pytest.fixture
def page():
    with BrowserSession(headless=True, timeout_ms=15000) as session:
        yield session._page


def _state(url="http://x/", body="a", success=False, form=True, mutations=0, boundary=0):
    return PageState(url=url, body_hash=body_hash(body), success_present=success,
                     form_present=form, mutations=mutations, boundary=boundary)


# -- the evidence rules, without a browser ---------------------------------

def test_a_navigation_that_changed_the_url_is_evidence():
    proven, evidence, _ = evaluate_evidence(
        before=_state(url="http://x/form"), after=_state(url="http://x/thanks", form=False),
        status=200, navigation=True,
    )
    assert proven and evidence == EVIDENCE_NAVIGATION


def test_a_url_change_without_a_navigation_is_not_evidence():
    proven, evidence, reason = evaluate_evidence(
        before=_state(url="http://x/form"), after=_state(url="http://x/thanks"),
        status=200, navigation=False,
    )
    assert not proven and evidence is None and "changed because of it" in reason


def test_a_success_selector_that_was_already_there_is_not_evidence():
    proven, evidence, _ = evaluate_evidence(
        before=_state(success=True), after=_state(success=True, mutations=5, boundary=0),
        status=200, navigation=False,
    )
    assert not proven and evidence is None


def test_a_mutation_before_the_response_boundary_is_not_evidence():
    proven, evidence, _ = evaluate_evidence(
        before=_state(success=False), after=_state(success=True, mutations=3, boundary=3),
        status=200, navigation=False,
    )
    assert not proven and evidence is None


def test_a_mutation_after_the_boundary_is_evidence_when_the_response_succeeded():
    proven, evidence, _ = evaluate_evidence(
        before=_state(success=False), after=_state(success=True, mutations=4, boundary=3),
        status=200, navigation=False,
    )
    assert proven and evidence == EVIDENCE_SUCCESS_SELECTOR


def test_a_failed_correlated_response_is_never_evidence():
    proven, _, reason = evaluate_evidence(
        before=_state(), after=_state(body="b", mutations=9, boundary=1), status=500,
        navigation=False,
    )
    assert not proven and "status 500" in reason


def test_no_correlated_response_is_never_evidence():
    proven, _, reason = evaluate_evidence(
        before=_state(), after=_state(body="b", mutations=9, boundary=1), status=None,
        navigation=False,
    )
    assert not proven and "no correlated response" in reason


def test_a_body_change_after_the_boundary_is_evidence():
    proven, evidence, _ = evaluate_evidence(
        before=_state(body="before"), after=_state(body="after", success=False, form=True,
                                                   mutations=2, boundary=1),
        status=200, navigation=False,
    )
    assert proven and evidence == EVIDENCE_BODY_CHANGED


# -- the real browser ------------------------------------------------------

@pytest.mark.integration
def test_a_form_post_is_proven_by_its_own_navigation(page, site):
    page.goto(site.url("/form?result=ok"), wait_until="domcontentloaded")
    submission = Submitter(page).submit(form_selector="#f", success_selector="#done",
                                        submit_selector="#go")
    assert submission.proven is True, submission.as_dict()
    assert submission.evidence == EVIDENCE_NAVIGATION
    assert submission.status == 200
    assert submission.request["is_navigation"] is True


@pytest.mark.integration
def test_a_failing_form_post_is_not_a_submission(page, site):
    page.goto(site.url("/form?result=500"), wait_until="domcontentloaded")
    submission = Submitter(page).submit(form_selector="#f", success_selector="#done",
                                        submit_selector="#go")
    assert submission.proven is False
    assert submission.status == 500


@pytest.mark.integration
def test_background_polling_does_not_make_a_failed_submission_pass(page, site):
    page.goto(site.url("/form?result=500&poll=1"), wait_until="domcontentloaded")
    page.wait_for_timeout(500)  # let a few polls happen, and show "Saved" in the page
    assert page.inner_text("#poll") == "Saved"
    submission = Submitter(page).submit(form_selector="#f", success_selector="#done",
                                        submit_selector="#go")
    assert submission.proven is False, submission.as_dict()
    assert submission.status == 500


@pytest.mark.integration
def test_background_polling_positive_control(page, site):
    page.goto(site.url("/form?result=ok&poll=1"), wait_until="domcontentloaded")
    page.wait_for_timeout(300)
    submission = Submitter(page).submit(form_selector="#f", success_selector="#done",
                                        submit_selector="#go")
    assert submission.proven is True, submission.as_dict()


@pytest.mark.integration
def test_a_fetch_submission_is_proven_by_its_correlated_response(page, site):
    page.goto(site.url("/fetch?result=ok"), wait_until="domcontentloaded")
    submission = Submitter(page).submit(form_selector="#f", success_selector="#done",
                                        submit_selector="#go", endpoint=site.url("/api/submit?result=ok"))
    assert submission.proven is True, submission.as_dict()
    assert submission.matches == 1
    assert submission.evidence == EVIDENCE_SUCCESS_SELECTOR


@pytest.mark.integration
def test_a_dom_update_immediately_after_the_response_is_captured(page, site):
    """The page inserts the success node in the same task that receives the response."""
    page.goto(site.url("/fetch?result=ok"), wait_until="domcontentloaded")
    submission = Submitter(page).submit(form_selector="#f", success_selector="#done",
                                        submit_selector="#go", endpoint=site.url("/api/submit?result=ok"))
    assert submission.after is not None
    assert submission.after.success_present is True
    assert submission.after.mutations > submission.after.boundary, submission.as_dict()
    assert submission.proven is True


@pytest.mark.integration
def test_a_failing_correlated_response_is_not_a_submission(page, site):
    page.goto(site.url("/fetch?result=500"), wait_until="domcontentloaded")
    submission = Submitter(page).submit(form_selector="#f", success_selector="#done",
                                        submit_selector="#go", endpoint=site.url("/api/submit?result=500"))
    assert submission.proven is False
    assert submission.status == 500


@pytest.mark.integration
def test_a_second_request_to_the_endpoint_makes_correlation_ambiguous(page, site):
    page.goto(site.url("/fetch?result=ok&heartbeat=1"), wait_until="domcontentloaded")
    page.wait_for_timeout(350)
    submission = Submitter(page).submit(form_selector="#f", success_selector="#done",
                                        submit_selector="#go", endpoint=site.url("/api/submit?result=ok"))
    assert submission.proven is False
    assert submission.matches > 1
    assert "ambiguous" in submission.reason


@pytest.mark.integration
def test_a_request_that_predates_the_submission_is_not_the_submission(page, site):
    page.goto(site.url("/fetch?result=ok&prefire=1"), wait_until="domcontentloaded")
    page.wait_for_timeout(300)
    submission = Submitter(page).submit(form_selector="#f", success_selector="#done",
                                        submit_selector="#go", endpoint=site.url("/api/submit?result=ok"))
    assert submission.proven is False
    assert submission.matches == 0
    assert "unverified" in submission.reason


@pytest.mark.integration
def test_the_nonce_reaches_only_the_submission_request(page, site):
    """The specialist's point: a page-wide header would have stamped every request."""
    site.requests.clear()
    page.goto(site.url("/fetch?result=ok&poll=1"), wait_until="domcontentloaded")
    page.wait_for_timeout(500)
    submission = Submitter(page).submit(form_selector="#f", success_selector="#done",
                                        submit_selector="#go", endpoint=site.url("/api/submit?result=ok"))
    assert submission.proven is True
    polls = [request for request in site.requests if request["path"] == "/api/poll"]
    submits = [request for request in site.requests if request["path"] == "/api/submit"]
    assert polls, "the polling requests have to have happened for this test to mean anything"
    assert all(request["nonce_header"] is None for request in polls)
    assert [request["nonce_header"] for request in submits] == [submission.nonce]
