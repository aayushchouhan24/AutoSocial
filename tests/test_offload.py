"""Offload: a job runs on a worker (files go there and back through S3), and runs here when no worker is alive.
Needs AWS access to the S3 bucket (S3_BUCKET); skips without it.
Run: .venv/Scripts/python -m tests.test_offload"""
import os
import tempfile
import threading
import time
from pathlib import Path

import mongomock
import pymongo

os.environ["MONGO_URI"] = "mongodb://localhost/autosocial_test"
os.environ.setdefault("S3_BUCKET", "autosocial-media-329599656829")
os.environ["JOB_PREFIX"] = "test-jobs"          # never touch the live servers' job files
pymongo.MongoClient = mongomock.MongoClient

from autosocial import db, offload, storage  # noqa: E402


def shout(src, dst, n=1):
    """the 'heavy work': read a file, write an upper-cased copy, return the output path"""
    Path(dst).write_text(Path(src).read_text().upper() * n)
    return Path(dst), "ok"


def test_offload():
    offload.FUNCS["shout"] = "tests.test_offload:shout"
    d = Path(tempfile.mkdtemp())
    src, dst = d / "in.txt", d / "out.txt"

    # 1) no worker alive -> runs here
    src.write_text("hello")
    calls = []
    out = offload.run("shout", (src, dst), {"n": 2}, [src], [dst], lambda: calls.append(1) or shout(src, dst, 2))
    assert calls == [1] and out[0].read_text() == "HELLOHELLO"

    # 2) a worker is alive -> runs there, file comes back through S3
    dst.unlink()
    threading.Thread(target=offload.work_forever, kwargs={"slots": 1}, daemon=True).start()
    for _ in range(50):
        offload._alive["at"] = 0
        if offload.worker():
            break
        time.sleep(0.2)
    assert offload.worker(), "worker never came up"
    src.write_text("hello")
    out = offload.run("shout", (src, dst), {"n": 3}, [src], [dst], lambda: (_ for _ in ()).throw(AssertionError("ran locally")))
    assert out[1] == "ok" and dst.read_text() == "HELLOHELLOHELLO", dst.read_text()
    assert not storage._s3().list_objects_v2(Bucket=storage.BUCKET, Prefix="test-jobs/").get("KeyCount"), "job files left in S3"


if __name__ == "__main__":
    test_offload()
    print("ok")
