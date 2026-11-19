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


def test_orphans_and_room():
    """Dead jobs never fill the worker's slots: has_room sees free slots again once orphans are dropped."""
    rj, wk = db.col("rjobs"), db.col("workers")
    rj.delete_many({}), wk.delete_many({})
    wk.insert_one({"_id": "w1", "ts": time.time(), "slots": 2})
    offload._alive.update(at=0, name=None)
    now = time.time()
    rj.insert_many([{"_id": 1, "status": "running", "worker": "w1", "created_at": now},
                    {"_id": 2, "status": "queued", "created_at": now},
                    {"_id": 3, "status": "running", "worker": "w2", "created_at": now}])
    assert not offload.has_room()
    offload.drop_orphans("w1")                     # worker w1 restarted: only its own running job dies
    assert rj.find_one({"_id": 1})["status"] == "abandoned" and rj.find_one({"_id": 3})["status"] == "running"
    offload.drop_orphans()                         # main restarted: every open job is an orphan
    assert rj.count_documents({"status": {"$in": ["queued", "running"]}}) == 0 and offload.has_room()
    rj.insert_one({"_id": 4, "status": "running", "worker": "w1", "created_at": now - 4 * 3600})
    rj.insert_one({"_id": 5, "status": "running", "worker": "w1", "created_at": now - 4 * 3600})
    assert offload.has_room(), "jobs older than 3 h must not count"
    calls = []                                     # spill: worker full -> runs here without queueing
    rj.insert_many([{"_id": 6, "status": "running", "created_at": now}, {"_id": 7, "status": "queued", "created_at": now}])
    offload.run("shout", (), {}, [], [], lambda: calls.append(1), spill=True)
    assert calls == [1] and rj.count_documents({}) == 7
    rj.delete_many({}), wk.delete_many({})
    offload._alive.update(at=0, name=None)


if __name__ == "__main__":
    test_orphans_and_room()
    test_offload()
    print("ok")
