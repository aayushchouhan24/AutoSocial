"""Send CPU-heavy work to the worker server, or do it here when there is no worker.

A job = a whitelisted function + JSON args + the files it needs (input paths) and the files it makes (output paths).
Both servers use the same folder layout, so a path means the same file on either machine. Files travel through
S3 (jobs/<id>/...). The main server only hands a job over while a worker has sent a heartbeat in the last
WORKER_STALE seconds; if the worker stops answering, or the job fails there, the main server does it itself.
Shared assets the work reads (sound effects, music) are mirrored to S3 by the main server and pulled by the worker."""
import os
import socket
import time
from pathlib import Path

from . import db, storage
from .config import DATA
from .events import log

WORKER_STALE = 30          # seconds without a heartbeat = no worker
ROLE = os.getenv("ROLE", "main").strip().lower()
SHARED = ("sfx", "music")  # DATA folders the worker needs a copy of
FUNCS = {                  # job kind -> "module:function"
    "render_short": "autosocial.render:render",
    "scenes": "autosocial.scenes:_node_render",
    "motion": "autosocial.longform:_motion_batch_here",
    "part": "autosocial.longform:part",
}
_alive = {"at": 0.0, "name": None}
JOBS = os.getenv("JOB_PREFIX", "jobs").strip("/")     # S3 folder for job files (tests use their own)
# Remotion work (Editor scenes, Director motion graphics) is fastest on the main server's GPU, so it stays there
# unless OFFLOAD_REMOTION=1; shorts rendering (CPU filters) always goes to a live worker.
REMOTION_OFF = os.getenv("OFFLOAD_REMOTION", "0") == "1"


def worker():
    """Name of a live worker, or None. Cached for 5 s."""
    if ROLE == "worker" or not storage.enabled() or os.getenv("OFFLOAD", "1") == "0":
        return None
    now = time.time()
    if now - _alive["at"] > 5:
        w = db.col("workers").find_one({"ts": {"$gt": now - WORKER_STALE}}, sort=[("ts", -1)])
        _alive.update(at=now, name=w["_id"] if w else None)
    return _alive["name"]


# ---------------------------------------------------------------- JSON <-> Python (paths survive the trip)
def enc(x):
    if isinstance(x, Path):
        return {"__path__": str(x)}
    if isinstance(x, (list, tuple, set)):
        return {"__list__": [enc(v) for v in x], "__kind__": type(x).__name__}
    if isinstance(x, dict):
        return {"__dict__": [[enc(k), enc(v)] for k, v in x.items()]}
    return x


def dec(x):
    if isinstance(x, dict):
        if "__path__" in x:
            return Path(x["__path__"])
        if "__list__" in x:
            v = [dec(i) for i in x["__list__"]]
            return {"tuple": tuple, "set": set}.get(x.get("__kind__"), list)(v)
        if "__dict__" in x:
            return {dec(k): dec(v) for k, v in x["__dict__"]}
    return x


def _put(path: Path, key: str):
    storage._s3().upload_file(str(path), storage.BUCKET, key)


def _get(key: str, path: Path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    storage._s3().download_file(storage.BUCKET, key, str(path))


def _drop(jid):
    try:
        objs = [{"Key": o["Key"]} for o in storage._s3().list_objects_v2(Bucket=storage.BUCKET, Prefix=f"{JOBS}/{jid}/").get("Contents", [])]
        if objs:
            storage._s3().delete_objects(Bucket=storage.BUCKET, Delete={"Objects": objs})
    except Exception:
        pass


def has_room():
    """A live worker with a free slot (jobs queued or running < its slots)."""
    name = worker()
    if not name:
        return False
    w = db.col("workers").find_one({"_id": name}) or {}
    return db.col("rjobs").count_documents({"status": {"$in": ["queued", "running"]},
                                            "created_at": {"$gt": time.time() - 3 * 3600}}) < (w.get("slots") or 1)


def drop_orphans(worker_name=None):
    """Jobs nobody is waiting for any more: on the main server's start (every job's waiter died with the old
    process), or a worker's own running jobs on its start (they died with it). Left open they fill the worker's
    slots for good and all work piles up on the main server."""
    flt = {"status": {"$in": ["queued", "running"]}}
    if worker_name:
        flt = {"status": "running", "worker": worker_name}
    n = db.col("rjobs").update_many(flt, {"$set": {"status": "abandoned"}}).modified_count
    if n:
        log(f"offload: dropped {n} orphaned job(s)")


def run(kind, args, kwargs, inputs, outputs, local, progress=None, timeout=3 * 3600, spill=False):
    """Do `local()` on the worker if one is alive, else here. inputs/outputs: file paths (or folders for inputs)
    the job reads/writes. Returns what the function returns. spill=True: when the worker is full, do it here
    instead of queueing (both servers busy at once = fastest)."""
    if not (has_room() if spill else worker()):
        return local()
    jid = None
    try:
        jid = db.next_id("rjobs")
        files = []
        for p in inputs:
            p = Path(p)
            for f in ([x for x in p.rglob("*") if x.is_file()] if p.is_dir() else [p] if p.is_file() else []):
                k = f"{JOBS}/{jid}/in/{len(files)}"
                _put(f, k)
                files.append([str(f), k])
        db.col("rjobs").insert_one({"_id": jid, "id": jid, "kind": kind, "args": enc(list(args)), "kwargs": enc(kwargs),
                                    "files": files, "outputs": [str(o) for o in outputs], "status": "queued",
                                    "created_at": time.time(), "progress": None})
        t0, last_p = time.time(), None
        while True:
            time.sleep(1.5)
            j = db.col("rjobs").find_one({"_id": jid})
            if progress and j.get("progress") and j["progress"] != last_p:
                last_p = j["progress"]
                progress(last_p)
            if j["status"] == "done":
                for path, k in j.get("made") or []:
                    _get(k, Path(path))
                log(f"offload: {kind} #{jid} done on {j.get('worker')} in {time.time() - t0:.0f} s")
                return dec(j["result"])
            if j["status"] == "failed":
                raise RuntimeError(f"worker failed: {j.get('error', '')[:300]}")
            beat = db.col("workers").find_one({"_id": j.get("worker")}) if j.get("worker") else None
            if j["status"] == "queued" and not worker() or \
               j["status"] == "running" and (not beat or beat["ts"] < time.time() - WORKER_STALE * 2) or time.time() - t0 > timeout:
                db.col("rjobs").update_one({"_id": jid, "status": {"$in": ["queued", "running"]}}, {"$set": {"status": "abandoned"}})
                raise RuntimeError("worker stopped answering")
    except Exception as e:
        log(f"offload: {kind} {'#' + str(jid) if jid else ''} done here instead ({str(e)[:160]})", "warn")
        return local()
    finally:
        if jid:
            _drop(jid)


def mirror_shared():
    """Main server: keep sound effects and music in S3 so the worker has the same files (only new ones upload)."""
    if not storage.enabled() or ROLE == "worker":
        return
    have = set()
    for page in storage._s3().get_paginator("list_objects_v2").paginate(Bucket=storage.BUCKET, Prefix="shared/"):
        have |= {o["Key"] for o in page.get("Contents", [])}
    n = 0
    for d in SHARED:
        for f in (DATA / d).rglob("*"):
            k = "shared/" + storage.key(f)
            if f.is_file() and k not in have:
                _put(f, k)
                n += 1
    if n:
        log(f"offload: mirrored {n} shared asset file(s) to S3 for the worker")


# ---------------------------------------------------------------- the worker server
def pull_shared():
    for page in storage._s3().get_paginator("list_objects_v2").paginate(Bucket=storage.BUCKET, Prefix="shared/"):
        for o in page.get("Contents", []):
            p = DATA / o["Key"][len("shared/"):]
            if not p.exists():
                _get(o["Key"], p)


def work_forever(slots=None):
    """ROLE=worker: heartbeat, claim jobs, run them, hand results back. Runs `slots` jobs at once."""
    import importlib
    import threading
    import psutil
    name = socket.gethostname()
    drop_orphans(name)
    slots = slots or max(1, int(os.getenv("WORKER_SLOTS", "0")) or (psutil.cpu_count() or 4) * 3 // 8)   # 8 cores -> 3 jobs: busy, not thrashing
    busy = []

    def beat():
        while True:
            db.col("workers").update_one({"_id": name}, {"$set": {"ts": time.time(), "cpus": psutil.cpu_count(), "slots": slots,
                                                                   "load": psutil.getloadavg()[0], "running": len(busy)}}, upsert=True)
            time.sleep(10)

    def do(j):
        jid = j["_id"]
        try:
            for path, k in j["files"]:
                _get(k, Path(path))
            for o in j["outputs"]:                     # the function expects its folders to exist, as on the main server
                Path(o).parent.mkdir(parents=True, exist_ok=True)
            for a in _paths(dec(j["args"])):
                (a if not a.suffix else a.parent).mkdir(parents=True, exist_ok=True)
            mod, fn = FUNCS[j["kind"]].split(":")
            f = getattr(importlib.import_module(mod), fn)
            kw = dec(j["kwargs"]) or {}
            if j["kind"] == "scenes":
                kw["progress"] = lambda m: db.col("rjobs").update_one({"_id": jid}, {"$set": {"progress": m}})
            result = f(*dec(j["args"]), **kw)
            made = []
            for i, o in enumerate(j["outputs"]):
                p = Path(o)
                if p.is_file():
                    k = f"{JOBS}/{jid}/out/{i}"
                    _put(p, k)
                    made.append([str(p), k])
            # also send back files the function returned (e.g. a thumbnail) that weren't listed
            for v in _paths(result):
                if v.is_file() and str(v) not in {m[0] for m in made}:
                    k = f"{JOBS}/{jid}/out/r{len(made)}"
                    _put(v, k)
                    made.append([str(v), k])
            db.col("rjobs").update_one({"_id": jid}, {"$set": {"status": "done", "result": enc(result), "made": made, "done_at": time.time()}})
        except Exception as e:
            db.col("rjobs").update_one({"_id": jid}, {"$set": {"status": "failed", "error": f"{type(e).__name__}: {e}"[-1500:]}})
            log(f"worker: job #{jid} ({j['kind']}) failed: {e}", "error")
        finally:
            busy.remove(jid)
            for path, _ in j["files"]:                 # inputs were copies; outputs went back to the main server
                Path(path).unlink(missing_ok=True)

    from .render import ensure_sfx
    ensure_sfx()                                       # the generated sound effects live with the code, not in S3
    threading.Thread(target=beat, daemon=True).start()
    from . import stats
    threading.Thread(target=stats.publish_forever, daemon=True, name="stats-publish").start()   # for the Stats tab
    if storage.enabled():
        pull_shared()
    last_pull = time.time()
    log(f"worker {name} ready: {slots} job(s) at a time")
    while True:
        if time.time() - last_pull > 1800:
            last_pull = time.time()
            try:
                pull_shared()
            except Exception as e:
                log(f"worker: asset sync failed: {e}", "warn")
        if len(busy) < slots:
            j = db.col("rjobs").find_one_and_update({"status": "queued"}, {"$set": {"status": "running", "worker": name, "started_at": time.time()}},
                                                     sort=[("created_at", 1)])
            if j:
                busy.append(j["_id"])
                threading.Thread(target=do, args=(j,), daemon=True).start()
                continue
        time.sleep(1)


def files_in(*xs):
    """Existing data files named anywhere in xs (Path or str), minus the shared folders the worker already has."""
    shared = [DATA / s for s in SHARED]
    out = []
    for x in _paths(xs, strings=True):
        try:
            p = Path(x)
            if p.is_absolute() and p.is_file() and p.is_relative_to(DATA) and not any(p.is_relative_to(s) for s in shared) \
                    and p not in out:
                out.append(p)
        except (OSError, ValueError):
            pass
    return out


def _paths(x, strings=False):
    if isinstance(x, Path) or (strings and isinstance(x, str) and len(x) < 1024):
        yield x
    elif isinstance(x, (list, tuple, set)):
        for v in x:
            yield from _paths(v, strings)
    elif isinstance(x, dict):
        for v in x.values():
            yield from _paths(v, strings)


if __name__ == "__main__":
    work_forever()
