"""Prompt compaction keeps the information and drops the waste (padding, decimals, repeated chat spam).
Run: .venv/Scripts/python -m tests.test_prompt_compact"""
import os

import mongomock
import pymongo

os.environ.setdefault("MONGO_URI", "mongodb://localhost/autosocial_test")
pymongo.MongoClient = mongomock.MongoClient

from autosocial.judge import chat_text  # noqa: E402
from autosocial.media import timeline_text  # noqa: E402


def test_timeline():
    rows = [{"t": 0, "loud": -26.84, "motion": 28.4, "cut": False, "words": 0, "chat": 2, "mood": ""},
            {"t": 1, "loud": -21.2, "motion": 6.6, "cut": True, "words": 3, "chat": 14, "mood": "wtf"}]
    assert timeline_text(rows) == "t,loud_dB,motion,cut,words,chat,mood\n0,-27,28,,0,2\n1,-21,7,X,3,14,wtf"


def test_chat():
    t0 = 100.0
    lines = [(101.0, "a", "LUL"), (101.5, "b", "LUL LUL"), (102.0, "c", "lul"), (102.2, "d", "did he just jump??"),
             (103.0, "a", "LUL"), (104.0, "e", "W")]
    out = chat_text(lines, t0).splitlines()
    assert out[0].startswith("[   1.0] LUL  (x4 from 3 viewers, 1-3s)"), out
    assert "d: did he just jump??" in out[1] and "e: W" in out[2] and len(out) == 3
    assert chat_text([], t0) == ""


if __name__ == "__main__":
    test_timeline()
    test_chat()
    print("ok")
