"""A post must upload once, even when "Post now" and the scheduler hit it at the same time.
Run: .venv/Scripts/python -m tests.test_post_claim   (or pytest; needs mongomock, no real MongoDB)"""
import os
import threading
import time

import mongomock
import pymongo

os.environ["MONGO_URI"] = "mongodb://localhost/autosocial_test"
pymongo.MongoClient = mongomock.MongoClient     # autosocial.db connects at import

from autosocial import db, publisher  # noqa: E402


def test_same_post_uploads_once():
    aid = db.insert("accounts", dict(db.FIELDS["accounts"], platform="youtube", name="test"))
    mid = db.insert("moments", dict(db.FIELDS["moments"], status="approved", render_path="x.mp4"))
    pid = db.insert("posts", dict(db.FIELDS["posts"], moment_id=mid, account_id=aid, platform="youtube"))
    uploads = []

    def fake_upload(acc, m):
        uploads.append(m["id"])
        time.sleep(0.2)                    # keep the first upload in flight while the second call arrives
        return "ext1", "https://youtu.be/ext1"

    publisher.UPLOADERS["youtube"] = fake_upload
    s = publisher.Scheduler()
    threads = [threading.Thread(target=s._post_sync, args=(pid,)) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    s._post_sync(pid)                      # an already-posted post is never uploaded again

    assert uploads == [mid]
    assert db.find_one("posts", {"id": pid})["status"] == "posted"


if __name__ == "__main__":
    test_same_post_uploads_once()
    print("ok")
