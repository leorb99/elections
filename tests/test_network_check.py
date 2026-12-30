import urllib.error

from elections.tools.network_check import check


class _Response:
    status = 200


def test_answer_counts_as_reachable():
    result = check("x", "https://example.org", opener=lambda req, timeout: _Response())
    assert result.reachable
    assert result.detail == "HTTP 200"


def test_http_error_still_counts_as_reachable():
    def opener(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

    result = check("x", "https://example.org", opener=opener)
    assert result.reachable
    assert result.detail == "HTTP 401"


def test_connection_failure_counts_as_blocked():
    def opener(req, timeout):
        raise urllib.error.URLError("Connection refused")

    result = check("x", "https://example.org", opener=opener)
    assert not result.reachable
    assert "Connection refused" in result.detail
