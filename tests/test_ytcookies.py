"""YouTube cookies: only signed-in Netscape cookie files are accepted; a tested file replaces the old one, and a new
session drops every process's own copy. Run: .venv/Scripts/python -m tests.test_ytcookies"""
import os
import tempfile
from pathlib import Path

import mongomock
import pymongo

os.environ.setdefault("MONGO_URI", "mongodb://localhost/autosocial_test")
pymongo.MongoClient = mongomock.MongoClient

from autosocial import ytcookies  # noqa: E402

ROW = ".youtube.com\tTRUE\t/\tTRUE\t1999999999\t{}\tx"
GOOD = "# Netscape HTTP Cookie File\n" + "\n".join(ROW.format(n) for n in ("SID", "HSID", "PREF")) + "\n"


def test_format():
    assert ytcookies.valid_format(GOOD) is None
    assert ytcookies.valid_format("#HttpOnly_" + ROW.format("__Secure-3PSID")) is None
    assert "Netscape" in ytcookies.valid_format("SID=abc; HSID=def")
    assert "no youtube.com" in ytcookies.valid_format(".google.com\tTRUE\t/\tTRUE\t1\tSID\tx")
    assert "signed in" in ytcookies.valid_format(ROW.format("PREF") + "\n" + ROW.format("VISITOR_INFO1_LIVE"))


def test_replace():
    d = Path(tempfile.mkdtemp())
    main, copies = d / "youtube_cookies.txt", d / "copies"
    copies.mkdir()
    (copies / "rec-x.txt").write_text("old")
    saved = ytcookies.YT_COOKIES, ytcookies._YT_COOKIE_COPIES, ytcookies._test
    ytcookies.YT_COOKIES, ytcookies._YT_COOKIE_COPIES = main, copies
    try:
        ytcookies._test = lambda p: (False, "expired")
        try:
            ytcookies.replace(GOOD.encode())
            raise AssertionError("a file that fails the test must not be saved")
        except ValueError as e:
            assert "expired" in str(e) and not main.exists()
        ytcookies._test = lambda p: (True, "")
        st = ytcookies.replace(GOOD.encode())
        assert st["ok"] and st["present"] and main.read_text() == GOOD
        assert not (copies / "rec-x.txt").exists(), "processes must drop their copy of the old session"
        (copies / "rec-x.txt").write_text("rotated")
        ytcookies.check()                          # the periodic refresh keeps the copies
        assert (copies / "rec-x.txt").exists()
    finally:
        ytcookies.YT_COOKIES, ytcookies._YT_COOKIE_COPIES, ytcookies._test = saved


if __name__ == "__main__":
    test_format()
    test_replace()
    print("ok")
