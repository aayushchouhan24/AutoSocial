"""AI-written scene code may only use the kit and render libraries, and nothing that reaches the network.
Run: .venv/Scripts/python -m tests.test_scene_check"""
import os

import mongomock
import pymongo

os.environ.setdefault("MONGO_URI", "mongodb://localhost/autosocial_test")
pymongo.MongoClient = mongomock.MongoClient

from autosocial.scenes import _card_code, check  # noqa: E402

OK = '''import React from "react";
import { AbsoluteFill } from "remotion";
import { Stickman, Caption } from "../../kit";
export default function Scene() { return <svg xmlns="http://www.w3.org/2000/svg" />; }
'''
BAD = [
    'import fs from "fs";\nexport default function S() { return null; }',
    'export default function S() { fetch("/x"); return null; }',
    'export default function S() { return <img src="https://evil.example/a.png" />; }',
    'const m = import("x");\nexport default function S() { return null; }',
    'function S() { return null; }',
]


def test_check():
    check(OK)
    check(_card_code({"scene": "x", "narration": "Hello there", "vo": (0.25, 2.1), "card": 'Big "title"'}))
    for code in BAD:
        try:
            check(code)
        except ValueError:
            continue
        raise AssertionError(f"not blocked: {code}")


if __name__ == "__main__":
    test_check()
    print("ok")
