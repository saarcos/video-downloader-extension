import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "host"))
from downloads import Request, cookie_attempts, netscape_cookies  # noqa: E402

COOKIE = {"domain": ".example.com", "path": "/", "secure": True, "expirationDate": 1900000000.5, "name": "a", "value": "1"}


def attempts(url):
    return cookie_attempts(Request("id", url, "video", cookies=(COOKIE,)))


def test_youtube_uses_the_session_only_after_failing_without_it():
    assert attempts("https://www.youtube.com/watch?v=x") == [(), (COOKIE,)]
    assert attempts("https://youtu.be/x") == [(), (COOKIE,)]


def test_other_sites_use_the_session_from_the_start():
    assert attempts("https://x.com/a/status/1") == [(COOKIE,)]
    assert attempts("https://notyoutube.com/") == [(COOKIE,)]


def test_cookies_are_written_in_netscape_format():
    lines = netscape_cookies([COOKIE]).splitlines()
    assert lines[1].split("\t") == [".example.com", "TRUE", "/", "TRUE", "1900000000", "a", "1"]


def test_a_cookie_cannot_inject_another_line():
    evil = {**COOKIE, "value": "1\n.bank.com\tTRUE\t/\tTRUE\t0\tb\t2"}
    assert len(netscape_cookies([evil]).splitlines()) == 1
