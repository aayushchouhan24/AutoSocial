"""The waiting queue drops near-duplicates, low scorers once the queue is strong, and extras past queue_max.
Run: .venv/Scripts/python -m tests.test_prune_queue   (or pytest; needs mongomock, no real MongoDB)"""
import os
import tempfile
import time

import mongomock
import pymongo

os.environ["MONGO_URI"] = "mongodb://localhost/autosocial_test"
pymongo.MongoClient = mongomock.MongoClient     # autosocial.db connects at import

from autosocial import db, publisher  # noqa: E402


def _clip(score, title, channel="xqc", peak=0.0):
    f = tempfile.NamedTemporaryFile(suffix=".mp4", delete=False)
    f.close()
    return db.insert("moments", dict(db.FIELDS["moments"], status="approved", render_path=f.name, title=title, channel=channel,
                                     peak_ts=peak, created_at=time.time(), virality={"virality_score": score}))


def test_prune_queue():
    db.col("moments").delete_many({})
    cfg = {**db.settings(), "max_clip_age_hours": 24, "all_channels_min_score": 75, "queue_max": 4, "queue_low_score": 70}
    best = _clip(90, "xQc steals a tank from the army base", peak=1000)
    dup_time = _clip(80, "Completely different words here", peak=1100)           # same stream, 100 s later
    dup_title = _clip(85, "xQc steals the tank from army base", channel="lirik", peak=99999)
    names = ["Jerma fixes a stranger's car", "Lirik finds a dog on a jet ski", "Grandma outruns him on a scooter"]
    highs = [_clip(80 + i, t, channel=f"c{i}", peak=i * 9999) for i, t in enumerate(names)]
    low = _clip(60, "a boring low scoring clip", channel="zz", peak=5)
    drop = publisher.prune_queue(cfg)
    db.flush()                                                     # status writes go through a background writer
    st = {m["id"]: m["status"] for m in db.find("moments")}
    assert st[best] == "approved"
    assert st[dup_time] == "dismissed" and "similar" in drop[dup_time]
    assert st[dup_title] == "dismissed" and "similar" in drop[dup_title]
    assert st[low] == "dismissed"                                  # 4 high clips >= queue_max/2: low ones go
    assert sum(1 for i in highs if st[i] == "approved") == 3       # best + 3 highs = queue_max


if __name__ == "__main__":
    test_prune_queue()
    print("ok")
