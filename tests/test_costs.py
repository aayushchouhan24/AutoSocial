"""Claude calls are metered per feature and per item, and the report adds server, storage and AI.
Run: .venv/Scripts/python -m tests.test_costs   (mongomock; no AWS calls: S3 off, Cost Explorer stubbed)"""
import os
from types import SimpleNamespace

import mongomock
import pymongo

os.environ["MONGO_URI"] = "mongodb://localhost/autosocial_test"
os.environ.pop("S3_BUCKET", None)
pymongo.MongoClient = mongomock.MongoClient

from autosocial import costs, db  # noqa: E402


class EPlan:            # stands in for an output schema defined in autosocial.editor
    __module__ = "autosocial.editor"


def test_costs():
    db.col("costs").delete_many({})
    db.col("cost_items").delete_many({})
    costs._aws_bill = lambda now: {"services": [], "total": 0, "ok": True}
    use = SimpleNamespace(input_tokens=1_000_000, output_tokens=100_000, cache_read_input_tokens=0, cache_creation_input_tokens=0)
    with costs.ref("edit", 7):
        costs.claude(use, EPlan)          # $5 in + $2.50 out at the default prices
    costs.claude(use, EPlan)
    r = costs.report()
    ed = next(f for f in r["ai"] if f["feature"] == "editor")
    assert abs(ed["usd"] - 15.0) < 1e-6 and ed["calls"] == 2
    assert abs(r["items"]["edit"]["usd"] - 7.5) < 1e-6 and r["items"]["edit"]["count"] == 1
    assert r["projected"] >= r["so_far"] > 15 and any(s["what"].startswith("Server") for s in r["server"])


if __name__ == "__main__":
    test_costs()
    print("ok")
