import urllib.error

from elections.tools.network_check import (
    TRANSPARENCIA_KEY_HEADER,
    check,
    check_transparencia_key,
)


class _Response:
    status = 200


def _ok(req, timeout):
    return _Response()


def _http_error(code):
    def opener(req, timeout):
        raise urllib.error.HTTPError(req.full_url, code, "error", {}, None)

    return opener


def test_answer_counts_as_reachable():
    result = check("x", "https://example.org", opener=_ok)
    assert result.ok
    assert result.detail == "HTTP 200"


def test_http_error_still_counts_as_reachable():
    result = check("x", "https://example.org", opener=_http_error(401))
    assert result.ok
    assert result.detail == "HTTP 401"


def test_connection_failure_counts_as_blocked():
    def opener(req, timeout):
        raise urllib.error.URLError("Connection refused")

    result = check("x", "https://example.org", opener=opener)
    assert not result.ok
    assert "Connection refused" in result.detail


def test_key_check_sends_key_header():
    seen = {}

    def opener(req, timeout):
        seen["key"] = req.get_header(TRANSPARENCIA_KEY_HEADER.capitalize())
        seen["method"] = req.get_method()
        return _Response()

    assert check_transparencia_key("secret", opener=opener).ok
    assert seen == {"key": "secret", "method": "GET"}


def test_key_check_fails_when_key_is_rejected():
    result = check_transparencia_key("bad", opener=_http_error(401))
    assert not result.ok
    assert result.detail == "HTTP 401"
