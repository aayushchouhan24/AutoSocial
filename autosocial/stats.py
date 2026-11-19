"""Live machine stats for the Stats page: CPU, RAM, GPU, disks, network, processes, every 2 seconds, with the
last 15 minutes kept in memory for charts. One background thread samples; requests only read."""
import os
import shutil
import subprocess
import threading
import time
from collections import deque

import psutil

EVERY = 2.0
HISTORY = deque(maxlen=int(15 * 60 / EVERY))
LATEST: dict = {}
_lock = threading.Lock()
_procs: dict = {}            # pid -> psutil.Process (cpu_percent needs the same object between samples)
_started = False

KINDS = [("chrome-headless", "Scene renderer (Chrome)"), ("gen.mjs", "Scene renderer"), ("render.mjs", "Motion renderer"),
         ("streamlink", "Stream recorder"), ("ffmpeg", "ffmpeg (video)"), ("tts_worker", "Voice (TTS)"), ("yt-dlp", "yt-dlp"),
         ("run.py", "AutoSocial app"), ("uvicorn", "AutoSocial app"), ("nginx", "nginx"), ("node", "Node"), ("python", "Python")]


def _kind(name, cmd):
    s = f"{name} {cmd}"
    return next((label for k, label in KINDS if k in s), name)


def _gpu():
    if not shutil.which("nvidia-smi"):
        return None
    q = ("name,utilization.gpu,utilization.memory,memory.used,memory.total,temperature.gpu,power.draw,power.limit,"
         "clocks.sm,clocks.max.sm,utilization.encoder,utilization.decoder,pstate")
    try:
        out = subprocess.run(["nvidia-smi", f"--query-gpu={q}", "--format=csv,noheader,nounits"], capture_output=True,
                             text=True, timeout=5).stdout.strip().splitlines()
        apps = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,process_name,used_memory", "--format=csv,noheader,nounits"],
                              capture_output=True, text=True, timeout=5).stdout.strip().splitlines()
    except Exception:
        return None
    num = lambda v: float(v) if v.strip().replace(".", "", 1).isdigit() else None
    gpus = []
    for line in out:
        f = [x.strip() for x in line.split(",")]
        gpus.append({"name": f[0], "util": num(f[1]), "mem_util": num(f[2]), "mem_used": num(f[3]), "mem_total": num(f[4]),
                     "temp": num(f[5]), "power": num(f[6]), "power_limit": num(f[7]), "clock": num(f[8]), "clock_max": num(f[9]),
                     "enc": num(f[10]), "dec": num(f[11]), "pstate": f[12]})
    procs = []
    for line in apps:
        f = [x.strip() for x in line.split(",")]
        if len(f) == 3 and f[0].isdigit():
            procs.append({"pid": int(f[0]), "name": os.path.basename(f[1]), "mem": num(f[2])})
    return {"gpus": gpus, "procs": procs}


def _sample(prev):
    now = time.time()
    cpu = psutil.cpu_percent(percpu=True)
    vm, sw = psutil.virtual_memory(), psutil.swap_memory()
    dio, nio = psutil.disk_io_counters(perdisk=True), psutil.net_io_counters(pernic=True)
    dt = max(0.5, now - prev["t"]) if prev else None
    disks = []
    for part in psutil.disk_partitions(all=False):
        if part.fstype in ("squashfs", "tmpfs", "overlay") or part.mountpoint.startswith(("/snap", "/boot/efi")):
            continue
        try:
            u = psutil.disk_usage(part.mountpoint)
        except Exception:
            continue
        disks.append({"mount": part.mountpoint, "device": part.device, "fs": part.fstype, "total": u.total, "used": u.used,
                      "free": u.free, "pct": u.percent})
    io = []
    for name, c in dio.items():
        if name.startswith(("loop", "ram")):
            continue
        p = prev and prev["dio"].get(name)
        io.append({"disk": name, "read": (c.read_bytes - p.read_bytes) / dt if p else 0, "write": (c.write_bytes - p.write_bytes) / dt if p else 0,
                   "riops": (c.read_count - p.read_count) / dt if p else 0, "wiops": (c.write_count - p.write_count) / dt if p else 0,
                   "busy": min(100.0, (getattr(c, "busy_time", 0) - getattr(p, "busy_time", 0)) / (dt * 10)) if p else 0})
    net = []
    for name, c in nio.items():
        if name == "lo":
            continue
        p = prev and prev["nio"].get(name)
        net.append({"nic": name, "rx": (c.bytes_recv - p.bytes_recv) / dt if p else 0, "tx": (c.bytes_sent - p.bytes_sent) / dt if p else 0,
                    "rx_total": c.bytes_recv, "tx_total": c.bytes_sent, "errors": c.errin + c.errout, "drops": c.dropin + c.dropout})
    # processes: cpu% between samples needs the same Process objects
    seen, plist = set(), []
    for pr in psutil.process_iter(["pid", "name", "cmdline", "memory_info", "num_threads", "username", "create_time"]):
        pid = pr.info["pid"]
        if pid == 0:                                  # "System Idle Process" (Windows) is not real work
            continue
        seen.add(pid)
        if pid not in _procs:
            _procs[pid] = pr
            try:
                pr.cpu_percent(None)
            except Exception:
                pass
            continue
        try:
            c = _procs[pid].cpu_percent(None)
        except Exception:
            continue
        cmd = " ".join(pr.info["cmdline"] or [])[:200]
        mem = pr.info["memory_info"].rss if pr.info["memory_info"] else 0
        plist.append({"pid": pid, "name": pr.info["name"], "kind": _kind(pr.info["name"] or "", cmd), "cpu": round(c, 1),
                      "mem": mem, "threads": pr.info["num_threads"], "user": pr.info["username"], "cmd": cmd,
                      "age": now - (pr.info["create_time"] or now)})
    for pid in list(_procs):
        if pid not in seen:
            del _procs[pid]
    groups = {}
    for p in plist:
        g = groups.setdefault(p["kind"], {"kind": p["kind"], "count": 0, "cpu": 0.0, "mem": 0})
        g["count"] += 1
        g["cpu"] += p["cpu"]
        g["mem"] += p["mem"]
    temps = {}
    try:
        for k, v in (psutil.sensors_temperatures() or {}).items():
            temps[k] = max((x.current for x in v), default=None)
    except Exception:
        pass
    freq = psutil.cpu_freq()
    try:
        conns = len(psutil.net_connections(kind="inet"))
    except Exception:
        conns = None
    gpu = _gpu()
    s = {
        "t": now, "cpu": {"total": round(sum(cpu) / len(cpu), 1), "cores": cpu, "count": psutil.cpu_count(), "load": psutil.getloadavg(),
                          "freq": freq.current if freq else None, "freq_max": freq.max if freq else None,
                          "times": psutil.cpu_times_percent()._asdict()},
        "ram": {"total": vm.total, "used": vm.total - vm.available, "available": vm.available, "pct": vm.percent,
                "cached": getattr(vm, "cached", 0), "buffers": getattr(vm, "buffers", 0),
                "swap_total": sw.total, "swap_used": sw.used, "swap_pct": sw.percent},
        "disks": disks, "io": io, "net": net, "gpu": gpu, "temps": temps,
        "sys": {"boot": psutil.boot_time(), "procs": len(plist), "threads": sum(p["threads"] or 0 for p in plist), "conns": conns,
                "host": os.uname().nodename if hasattr(os, "uname") else ""},
        "top_cpu": sorted(plist, key=lambda p: -p["cpu"])[:15],
        "top_mem": sorted(plist, key=lambda p: -p["mem"])[:15],
        "groups": sorted(groups.values(), key=lambda g: -g["cpu"]),
    }
    point = {"t": now, "cpu": s["cpu"]["total"], "ram": vm.percent, "load": s["cpu"]["load"][0],
             "rx": sum(n["rx"] for n in net), "tx": sum(n["tx"] for n in net),
             "read": sum(d["read"] for d in io), "write": sum(d["write"] for d in io),
             "gpu": gpu["gpus"][0]["util"] if gpu and gpu["gpus"] else None,
             "vram": (gpu["gpus"][0]["mem_used"] / gpu["gpus"][0]["mem_total"] * 100) if gpu and gpu["gpus"] and gpu["gpus"][0]["mem_total"] else None}
    return s, point, {"t": now, "dio": dio, "nio": nio}


def _loop():
    prev = None
    while True:
        try:
            s, point, prev = _sample(prev)
            with _lock:
                LATEST.clear()
                LATEST.update(s)
                HISTORY.append(point)
        except Exception as e:
            print(f"stats sampler: {e}", flush=True)
        time.sleep(EVERY)


def start():
    global _started
    if not _started:
        _started = True
        threading.Thread(target=_loop, daemon=True, name="stats").start()


def publish_forever(role="worker", every=4.0):
    """Write this machine's live stats to Mongo so the panel (on the main server) can show them."""
    import socket
    from . import db
    start()
    name = socket.gethostname()
    while True:
        try:
            with _lock:
                doc = {"role": role, "ts": time.time(), "now": dict(LATEST), "history": list(HISTORY)}
            db.col("machine_stats").replace_one({"_id": name}, {"_id": name, **doc}, upsert=True)
        except Exception as e:
            print(f"stats publish: {e}", flush=True)
        time.sleep(every)


def remote(name, since=0.0):
    from . import db
    d = db.col("machine_stats").find_one({"_id": name}) or {}
    return {"now": d.get("now") or {}, "history": [p for p in d.get("history") or [] if p["t"] > since],
            "age": time.time() - d["ts"] if d.get("ts") else None}


def snapshot(since=0.0):
    start()
    with _lock:
        return {"now": dict(LATEST), "history": [p for p in HISTORY if p["t"] > since]}
