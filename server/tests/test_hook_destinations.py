"""The hook URL check (SSRF guard): which destinations are refused and which pass."""
import ipaddress
import socket

import pytest

from tracedown_server.incidents.hooks import check_destination


def _fake_dns(monkeypatch, answer):
    """Make host names resolve to ``answer`` (a list of IPs) or fail (an exception class).

    localhost and IP literals keep using the real resolver: the Postgres test backend (see
    conftest.py) connects to localhost while this patch is still active during teardown, and a
    fake answer for it made the services job time out."""
    real = socket.getaddrinfo

    def getaddrinfo(host, port, *args, **kwargs):
        try:
            ipaddress.ip_address(host)
            literal = True
        except ValueError:
            literal = False
        if literal or host == "localhost":
            return real(host, port, *args, **kwargs)
        if isinstance(answer, type):
            raise answer(socket.EAI_NONAME, "not found")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port or 0)) for ip in answer]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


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
    _fake_dns(monkeypatch, ["10.0.0.5"])
    with pytest.raises(ValueError, match="non-public"):
        check_destination("https://internal.corp/hook")


def test_a_public_address_passes(monkeypatch):
    _fake_dns(monkeypatch, ["8.8.8.8"])
    check_destination("https://hooks.example-corp.com/hook")


def test_a_name_that_does_not_resolve_passes_for_now(monkeypatch):
    """It is checked again at send time."""
    _fake_dns(monkeypatch, socket.gaierror)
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


@pytest.mark.parametrize("answer", [["10.0.0.5"], ["8.8.8.8"], socket.gaierror])
def test_localhost_still_resolves_while_names_are_faked(monkeypatch, answer):
    """Regression: a blanket fake answer broke the Postgres teardown, which connects to localhost."""
    _fake_dns(monkeypatch, answer)
    infos = socket.getaddrinfo("localhost", 5432, proto=socket.IPPROTO_TCP)
    assert all(ipaddress.ip_address(i[4][0]).is_loopback for i in infos)
