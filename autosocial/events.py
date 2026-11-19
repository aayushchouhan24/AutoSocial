"""Pub/sub hub that pushes live updates to every connected panel (websocket)."""
import asyncio
import time

from . import db

_clients: set[asyncio.Queue] = set()
_loop: asyncio.AbstractEventLoop | None = None


def bind_loop(loop):
    global _loop
    _loop = loop


def subscribe() -> asyncio.Queue:
    qu = asyncio.Queue(maxsize=500)
    _clients.add(qu)
    return qu


def unsubscribe(qu):
    _clients.discard(qu)


def _push(msg):
    for qu in list(_clients):
        try:
            qu.put_nowait(msg)
        except asyncio.QueueFull:
            pass


def on_loop(fn, *args):
    """Run fn on the app's event loop; safe to call from any thread (asyncio objects are not thread-safe)."""
    if _loop is None:
        return
    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        running = None
    if running is _loop:
        fn(*args)
    else:
        _loop.call_soon_threadsafe(fn, *args)


def publish(kind: str, data):
    """Safe to call from any thread."""
    on_loop(_push, {"type": kind, "data": data, "ts": time.time()})


def log(msg: str, level: str = "info"):
    line = f"[{time.strftime('%H:%M:%S')}] {level.upper():5} {msg}"
    try:
        print(line, flush=True)
    except UnicodeEncodeError:       # Windows console can't print emoji
        print(line.encode("ascii", "replace").decode(), flush=True)
    try:
        db.add_log(level, msg)
    except Exception:
        pass
    publish("log", {"level": level, "msg": msg})


_tasks: set = set()


def spawn(coro):
    """Start a background task and keep a reference to it: asyncio holds tasks weakly, so a bare
    create_task() can be garbage-collected before it finishes."""
    t = asyncio.ensure_future(coro)
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return t
