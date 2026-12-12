"""The hook URL check (SSRF guard): which destinations are refused and which pass."""
import socket

import pytest

from tracedown_server.incidents.hooks import check_destination


@pytest.fixture(autouse=True)
def _guard_on(monkeypatch):
    monkeypatch.delenv("TDN_HOOKS_ALLOW_PRIVATE", raising=False)


@pytest.mark.parametrize("url", [
    "https://127.0.0.1/hook",
    "https://10.0.0.5/hook",
    "https://192.168.1.10:8443/hook",
    "https://169.254.169.254/latest/meta-data",
    "https://[::1]/hook",
])
def test_private_and_loopback_addresses_are_refused(url):
    with pytest.raises(ValueError, match="non-public"):
        check_destination(url)


def test_a_name_that_resolves_to_a_private_address_is_refused(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda host, port, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 443))])
    with pytest.raises(ValueError, match="non-public"):
        check_destination("https://internal.corp/hook")


def test_a_public_address_passes(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda host, port, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))])
    check_destination("https://hooks.example-corp.com/hook")


def test_a_name_that_does_not_resolve_passes_for_now(monkeypatch):
    """It is checked again at send time."""
    def unresolvable(host, port, **kw):
        raise socket.gaierror(socket.EAI_NONAME, "not found")
    monkeypatch.setattr(socket, "getaddrinfo", unresolvable)
    check_destination("https://hooks.slack.test/T/B/x")


def test_by_default_tests_see_names_as_public(monkeypatch):
    """The conftest fixture makes every host name resolve to a public address."""
    check_destination("https://api.github.com")


def test_plain_http_and_other_schemes_are_refused():
    with pytest.raises(ValueError, match="must use https"):
        check_destination("http://hooks.slack.test/x")
    with pytest.raises(ValueError, match="http"):
        check_destination("ftp://hooks.slack.test/x")
    with pytest.raises(ValueError, match="http"):
        check_destination("https:///no-host")


def test_allow_private_lets_an_internal_proxy_through(monkeypatch):
    monkeypatch.setenv("TDN_HOOKS_ALLOW_PRIVATE", "1")
    check_destination("http://127.0.0.1:9000/hook")
