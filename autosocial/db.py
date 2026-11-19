"""MongoDB storage (Atlas). One collection per kind of record; every document keeps an integer `id`
(also its `_id`) so panel URLs and links between records stay simple numbers."""
import atexit
import copy
import datetime as _dt
import json
import os
import queue
import threading
import time

from collections import OrderedDict

from pymongo import ASCENDING, DESCENDING, MongoClient, ReturnDocument

from .config import DEFAULT_SETTINGS

MONGO_URI = os.getenv("MONGO_URI", "").strip().rstrip("\\")
if not MONGO_URI:
    raise SystemExit("MONGO_URI is not set in .env - AutoSocial stores everything in MongoDB.")

# every field a record can have, with its default (missing fields read back as these)
FIELDS = {
    "channels": dict(login=None, display_name=None, source="manual", enabled=1, priority=50, layout="auto",
                     facecam=None, url=None, created_at=None),
    "moments": dict(channel=None, peak_ts=None, start_ts=None, end_ts=None, score=None, category_guess=None,
                    signals=None, trigger="auto", status="detected", clip_path=None, transcript=None, judge=None,
                    render_path=None, thumb_path=None, title=None, description=None, hashtags=None, edits=None,
                    stream_title=None, game=None, error=None, virality=None, timeline=None,
                    created_at=None, updated_at=None),
    "posts": dict(moment_id=None, account_id=None, platform=None, scheduled_at=None, status="scheduled",
                  external_id=None, url=None, error=None, created_at=None, posted_at=None),
    "accounts": dict(platform=None, name=None, external_id=None, credentials=None, enabled=1,
                     slots=["10:00", "13:00", "16:00", "19:00", "22:00"], privacy="public", created_at=None),
    "logs": dict(ts=None, level=None, msg=None),
    # panel login (Google). hasAccess on = the panel works for this person, off = "access denied"
    "users": dict(email=None, name=None, picture=None, hasAccess=False, isAdmin=False, created_at=None,
                  last_login=None),
}

_client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=15000, tz_aware=False)
_client.admin.command("ping")
_db = _client.get_default_database()
if _db is None:
    raise SystemExit("MONGO_URI must include a database name (…mongodb.net/<name>?…)")


def col(name):
    return _db[name]


def jl(v, default=None):
    """Read a value that older code stored as a JSON string; native values pass through."""
    if isinstance(v, (str, bytes)):
        try:
            return json.loads(v)
        except Exception:
            return default if default is not None else v
    return default if v is None else v


def _norm(name, d):
    if d is None:
        return None
    d.pop("_id", None)
    base = FIELDS.get(name, {})
    return {**{k: (list(v) if isinstance(v, list) else v) for k, v in base.items()}, **d}


# ---------- generic helpers
def find(name, flt=None, sort=None, limit=0, fields=None):
    proj = {f: 1 for f in fields} | {"id": 1} if fields else None
    cur = _db[name].find(flt or {}, proj)
    if sort:
        cur = cur.sort(sort)
    if limit:
        cur = cur.limit(int(limit))
    return [_norm(name, d) for d in cur]


def find_one(name, flt=None, sort=None):
    r = find(name, flt, sort=sort, limit=1)
    return r[0] if r else None


def count(name, flt=None):
    return _db[name].count_documents(flt or {})


def exists(name, flt):
    return _db[name].find_one(flt, {"_id": 1}) is not None


def next_id(name):
    c = _db["counters"].find_one_and_update({"_id": name}, {"$inc": {"seq": 1}}, upsert=True,
                                            return_document=ReturnDocument.AFTER)
    return c["seq"]


def insert(name, doc):
    i = next_id(name)
    _db[name].insert_one({**doc, "_id": i, "id": i})
    return i


def update(name, flt, /, values=None, many=True, **kw):   # positional-only: a field called "name" goes in kw
    values = {**(values or {}), **kw}
    if not values:
        return 0
    if name == "moments":
        _forget(flt)
    fn = _db[name].update_many if many else _db[name].update_one
    return fn(flt, {"$set": values}).modified_count


def delete(name, flt):
    if name == "moments":
        _forget(flt)
    return _db[name].delete_many(flt).deleted_count


# ---------- settings
_settings_cache = [0.0, None]      # read every second by the live detector: keep a copy


def settings():
    if _settings_cache[1] is None or time.time() - _settings_cache[0] > 30:   # this app is the only writer
        s = dict(DEFAULT_SETTINGS)
        for r in _db["settings"].find():
            s[r["_id"]] = r.get("value")
        _settings_cache[:] = [time.time(), s]
    return dict(_settings_cache[1])


def setting(key):
    return settings().get(key, DEFAULT_SETTINGS.get(key))


def set_settings(values: dict):
    for k, v in values.items():
        if k in DEFAULT_SETTINGS:
            _db["settings"].update_one({"_id": k}, {"$set": {"value": v}}, upsert=True)
    _settings_cache[1] = None


# ---------- moments
JSON_FIELDS = ("signals", "transcript", "judge", "edits", "virality", "timeline")


# Clips in the pipeline are read/written many times each. Keep a copy of recent ones in memory and write
# changes to MongoDB in order from a background thread (this app is the only writer of moments).
_mcache: "OrderedDict[int, dict]" = OrderedDict()
_mlock = threading.Lock()
_mq: "queue.Queue[tuple]" = queue.Queue()


def _forget(flt):
    with _mlock:
        if isinstance(flt, dict) and isinstance(flt.get("id"), int):
            _mcache.pop(flt["id"], None)
        else:
            _mcache.clear()


def moment(mid):
    mid = int(mid)
    with _mlock:
        if mid in _mcache:
            _mcache.move_to_end(mid)
            return copy.deepcopy(_mcache[mid])
    m = find_one("moments", {"id": mid})
    if m:
        for f in JSON_FIELDS:
            m[f] = jl(m.get(f))
        with _mlock:
            _mcache[mid] = copy.deepcopy(m)
            while len(_mcache) > 300:
                _mcache.popitem(last=False)
    return m


def update_moment(mid, **fields):
    mid = int(mid)
    fields["updated_at"] = time.time()
    for f in JSON_FIELDS:
        if isinstance(fields.get(f), (str, bytes)):
            fields[f] = jl(fields[f])
    v = fields.get("virality")
    if "virality" in fields:       # sortable copy of the critic score
        fields["vscore"] = int((v or {}).get("virality_score") or 0) if isinstance(v, dict) else 0
    fields = copy.deepcopy(fields)
    with _mlock:
        if mid in _mcache:
            _mcache[mid].update(copy.deepcopy(fields))
    _mq.put((mid, fields))


def _moment_writer():
    while True:
        mid, fields = _mq.get()
        for attempt in range(5):
            try:
                _db["moments"].update_one({"id": mid}, {"$set": fields})
                break
            except Exception as e:
                print(f"moment write retry: {type(e).__name__}", flush=True)
                time.sleep(2 * (attempt + 1))
        _mq.task_done()


def flush(timeout=20):
    """Wait until queued clip writes reach MongoDB (used at shutdown)."""
    end = time.time() + timeout
    while _mq.unfinished_tasks and time.time() < end:
        time.sleep(0.1)


threading.Thread(target=_moment_writer, daemon=True, name="mongo-moments").start()
atexit.register(flush)


_log_q: "queue.Queue[dict]" = queue.Queue(maxsize=5000)


def add_log(level, msg):
    """Never blocks: log lines are written to MongoDB in batches by a background thread."""
    try:
        _log_q.put_nowait({"ts": time.time(), "level": level, "msg": msg, "at": _dt.datetime.utcnow()})
    except queue.Full:
        pass


def _log_writer():
    while True:
        batch = [_log_q.get()]
        time.sleep(1)
        while not _log_q.empty() and len(batch) < 500:
            batch.append(_log_q.get_nowait())
        try:
            _db["logs"].insert_many(batch, ordered=False)
        except Exception as e:
            print(f"log write failed: {type(e).__name__}", flush=True)


threading.Thread(target=_log_writer, daemon=True, name="mongo-logs").start()


def logs(limit=300):
    return [{"id": str(d.pop("_id")), **d, "at": None} for d in
            _db["logs"].find().sort("_id", DESCENDING).limit(int(limit))]


# ---------- users (panel login)
def user(email):
    return find_one("users", {"email": (email or "").lower()})


def login_user(email, name, picture, admin_emails=()):
    email = email.lower()
    now = time.time()
    u = user(email)
    if not u:
        # admin emails from .env; with none set, the very first person to sign in becomes the admin
        admin = email in admin_emails or (not admin_emails and not exists("users", {"isAdmin": True}))
        insert("users", dict(email=email, name=name, picture=picture, hasAccess=admin, isAdmin=admin,
                             created_at=now, last_login=now))
    else:
        extra = {"hasAccess": True, "isAdmin": True} if email in admin_emails else {}
        update("users", {"email": email}, dict(name=name, picture=picture, last_login=now, **extra))
    return user(email)


# indexes
_db["channels"].create_index("login", unique=True)
_db["moments"].create_index([("status", ASCENDING), ("updated_at", ASCENDING)])
_db["moments"].create_index([("channel", ASCENDING), ("created_at", ASCENDING)])
_db["posts"].create_index("moment_id")
_db["posts"].create_index([("account_id", ASCENDING), ("created_at", ASCENDING)])
_db["posts"].create_index([("status", ASCENDING), ("scheduled_at", ASCENDING)])
_db["users"].create_index("email", unique=True)
_db["logs"].create_index("at", expireAfterSeconds=7 * 86400)      # logs auto-delete after a week

if not exists("accounts", {"platform": "export"}):
    insert("accounts", dict(platform="export", name="Export folder", enabled=1, slots=[], created_at=time.time()))


# ---------- "Editor is working" pause
# While an Editor job runs, the heavy services (shorts pipeline, Director, posting) wait, so the edit gets the
# CPU/GPU; stream recording and moment detection keep going. Paused time is tracked so queued clips aren't
# dropped as stale just for waiting out an edit.
_EBUSY = ["queued", "ingesting", "planning", "rendering"]
_busy = {"at": 0.0, "on": False, "since": 0.0}
_pauses: list = []                       # (start, end) of past pauses, newest last


def editor_busy():
    now = time.time()
    if now - _busy["at"] > 5:
        on = exists("eprojects", {"status": {"$in": _EBUSY}})
        if on and not _busy["on"]:
            _busy["since"] = now
        if not on and _busy["on"]:
            _pauses.append((_busy["since"], now))
            del _pauses[:-50]
        _busy.update(at=now, on=on)
    return _busy["on"]


def paused_since(ts):
    """Seconds the heavy services were paused for the Editor after `ts`."""
    now = time.time()
    total = sum(max(0.0, e - max(s, ts)) for s, e in _pauses if e > ts)
    if _busy["on"]:
        total += now - max(_busy["since"], ts)
    return total

