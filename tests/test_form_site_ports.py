"""The controlled form site must never bind a port the browser refuses.

Chromium will not navigate to a port on its restricted list, and it says so with
``net::ERR_UNSAFE_PORT`` before any request is made. The site binds port 0, so the
port is the operating system's choice, and on 2026-12-28 the owner's laptop chose
1723 for that free bind. Every test in ``tests/test_browser_submission.py`` then
failed at the first navigation, which is the correct outcome but not a useful one:
the page was never reachable, so nothing about submission was tested.

These tests hold the site to asking again instead. They are unit tests: the first
two use a stand-in server so the port sequence is the test's, not the machine's.
"""

from __future__ import annotations

import pytest

from sovereign_twin.acceptance import form_site


class StandInServer:
    """A server whose address is scripted, so a restricted port is repeatable."""

    def __init__(self, port: int, handler) -> None:
        self.server_address = ("127.0.0.1", port)
        self.handler = handler
        self.closed = False
        self.served = False

    def serve_forever(self) -> None:
        self.served = True

    def shutdown(self) -> None:
        self.served = False

    def server_close(self) -> None:
        self.closed = True


def scripted(monkeypatch, ports: list[int]) -> list[StandInServer]:
    """Make every bind take the next scripted port, and return what was created."""
    created: list[StandInServer] = []
    remaining = list(ports)

    def factory(_address, handler):
        server = StandInServer(remaining.pop(0), handler)
        created.append(server)
        return server

    monkeypatch.setattr(form_site, "HTTPServer", factory)
    return created


def test_a_restricted_port_is_closed_and_another_one_asked_for(monkeypatch):
    """The case that failed on the owner's machine: 1723 is refused, not used."""
    created = scripted(monkeypatch, [1723, 54321])

    site = form_site.FormSite()

    assert site.port == 54321, "the site must move on from a restricted port"
    assert site.base == "http://127.0.0.1:54321"
    assert [server.closed for server in created] == [True, False], (
        "the restricted bind must be closed before another is taken")


def test_every_restricted_port_in_a_row_is_skipped(monkeypatch):
    """Not just the first one: the loop keeps asking until the port is usable."""
    created = scripted(monkeypatch, [1723, 5060, 6697, 61000])

    site = form_site.FormSite()

    assert site.port == 61000
    assert [server.closed for server in created] == [True, True, True, False]


def test_a_machine_that_only_offers_restricted_ports_fails_with_a_sentence(monkeypatch):
    """A bounded loop, so a hostile port range cannot hang the suite."""
    created = scripted(monkeypatch, [1723] * 40)

    with pytest.raises(RuntimeError) as excinfo:
        form_site.FormSite()

    assert "restricted list" in str(excinfo.value)
    assert all(server.closed for server in created)


def test_the_restricted_set_names_the_ports_chromium_refuses():
    """The list has to carry the ports this suite could realistically be given."""
    for port in (1723, 5060, 5061, 6697, 10080, 6000, 6667):
        assert port in form_site.RESTRICTED_PORTS, port
    for port in (8080, 8443, 54321, 61000):
        assert port not in form_site.RESTRICTED_PORTS, port


def test_a_real_bind_never_lands_on_a_restricted_port():
    """The end-to-end claim, against the machine's own port allocation."""
    with form_site.FormSite() as site:
        assert site.port not in form_site.RESTRICTED_PORTS, site.port
        assert site.base == f"http://127.0.0.1:{site.port}"
