"""AI-written scene code may only use the kit and render libraries, and nothing that reaches the network.
Run: .venv/Scripts/python -m tests.test_scene_check"""
import os
from pathlib import Path

import mongomock
import pymongo

os.environ.setdefault("MONGO_URI", "mongodb://localhost/autosocial_test")
pymongo.MongoClient = mongomock.MongoClient

from autosocial import scenes  # noqa: E402
from autosocial.scenes import _card_code, check, is_3d  # noqa: E402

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


W3D = ('import React from "react";\nimport { World, Avatar } from "../../kit";\n'
       'export default function S() { return <><World time="day">{X}</World><Y/></>; }')


def test_world_html():
    check(W3D.replace("{X}", "<Avatar path={[[0, 0, 0]]} />").replace("<Y/>", "<div>hi</div>"))
    check(W3D.replace("{X}", '<Sequence layout="none" from={5}><Avatar path={[[0, 0, 0]]} /></Sequence>').replace("<Y/>", ""))
    for bad in ("<div>x</div>", "<Caption text='a' />", "<Sequence from={5}><mesh /></Sequence>"):
        try:
            check(W3D.replace("{X}", bad).replace("<Y/>", ""))
        except ValueError:
            continue
        raise AssertionError(f"not blocked: {bad}")
    try:
        check(W3D.replace("World, Avatar", "World, Avatar, Dragon").replace("{X}", "").replace("<Y/>", ""))
        raise AssertionError("missing kit name not caught")
    except ValueError as e:
        assert "Dragon" in str(e)
    for look in scenes.STYLES:                       # every style's stand-in card passes its own checks
        check(_card_code({"scene": "x", "vo": (0, 1), "card": "Hi"}, look))
    assert is_3d(W3D) and not is_3d(OK) and not is_3d(_card_code({"scene": "x", "vo": (0, 1)}, "stickman"))


def test_split(tmp=Path("data/_split_test")):
    """3D scenes render here, 2D ones go to the worker, both at once; results merge."""
    from autosocial import media, offload
    calls = {}
    saved = (offload.REMOTION_OFF, offload.worker, offload.run, scenes._node_render, media.has_gpu)
    offload.REMOTION_OFF, offload.worker = False, lambda: {"name": "w"}
    offload.run = lambda kind, args, kw, inputs, outs, local, progress=None: \
        calls.setdefault("away", ({"done": [s["id"] for s in args[3]], "failed": []}, inputs))[0]
    scenes._node_render = lambda jd, pub, size, b, work, progress: \
        calls.setdefault("here", {"done": [s["id"] for s in b], "failed": []})
    media.has_gpu = lambda: True
    try:
        batch = [{"id": f"S{i}", "out": tmp / f"scene{i}.mp4"} for i in range(3)]
        codes = {0: W3D, 1: OK, 2: OK}
        res = scenes._render_batch(tmp, tmp / "public", (1080, 1920), batch, codes, tmp, lambda m: None)
        assert calls["here"]["done"] == ["S0"], calls
        assert calls["away"][0]["done"] == ["S1", "S2"], calls
        assert sorted(res["done"]) == ["S0", "S1", "S2"]
        assert [x.name for x in calls["away"][1]] == ["S1.tsx", "S2.tsx", "public"]
    finally:
        offload.REMOTION_OFF, offload.worker, offload.run, scenes._node_render, media.has_gpu = saved


if __name__ == "__main__":
    test_check()
    test_world_html()
    test_split()
    print("ok")
