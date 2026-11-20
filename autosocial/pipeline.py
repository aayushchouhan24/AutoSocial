"""Moment -> extract -> transcribe -> AI judge -> render -> review queue (all live, as moments happen)."""
import asyncio
import json
import time

from . import costs, db, offload
from .config import CLIPS_DIR, DATA, RENDERS_DIR
from .config import per_source
from .events import log, publish
from pathlib import Path

from .critic import critic, editor, weighted_score
from .judge import fallback_verdict, judge
from .media import audio_holes, dead_air, detect_facecam, extract, frame, probe, timeline, timeline_text
from .render import render
from .transcribe import DEVANAGARI, hinglish, speech_language, to_clip_clock, transcribe

ACTIVE = ("detected", "extracting", "transcribing", "judging", "rendering", "critiquing", "editing")


def media_url(path):
    if not path:
        return None
    try:
        from pathlib import Path
        return "/media/" + Path(path).resolve().relative_to(DATA).as_posix()
    except ValueError:
        return None


def public(m):
    """Moment dict for the panel."""
    if not m:
        return m
    m = dict(m)
    v = int(m.get("updated_at") or 0)
    m["video_url"] = (media_url(m.get("render_path")) + f"?v={v}") if m.get("render_path") else None
    m["raw_url"] = media_url(m.get("clip_path"))
    m["thumb_url"] = (media_url(m.get("thumb_path")) + f"?v={v}") if m.get("thumb_path") else None
    m.pop("transcript", None) if isinstance(m.get("transcript"), dict) and len(json.dumps(m["transcript"])) > 20000 else None
    return m


class Pipeline:
    def __init__(self, manager):
        self.mgr = manager
        self.queue: asyncio.PriorityQueue = asyncio.PriorityQueue()   # best moments first
        self._seq = 0
        self.gpu = asyncio.Semaphore(1)       # whisper
        self.ai = asyncio.Semaphore(5)        # concurrent Claude calls
        self.enc = asyncio.Semaphore(2)       # concurrent renders

    def set_status(self, mid, status, **fields):
        db.update_moment(mid, status=status, **fields)
        publish("moment", public(db.moment(mid)))

    def _put(self, prio, kind, mid):
        self._seq += 1
        self.queue.put_nowait((prio, -self._seq, kind, mid))   # lower prio first; newest first on ties

    async def enqueue(self, mid):
        m = db.moment(mid) or {}
        # manual clips first, then the strongest detections
        prio = (-500 if m.get("trigger") == "manual" else -400 if str(m.get("channel", "")).startswith("yt-")
                else -float(m.get("score") or 0))   # manual, then your YouTube creators, then strongest
        self._put(prio, "process", mid)

    async def enqueue_rerender(self, mid, improve=False):
        self._put(-1000, "improve" if improve else "rerender", mid)    # your actions jump the queue

    async def resume(self):
        for m in db.find("moments", {"status": {"$in": list(ACTIVE)}}, fields=["id"]):
            await self.enqueue(m["id"])

    async def run(self, workers=12):
        await asyncio.gather(*(self._worker() for _ in range(workers)))

    async def _worker(self):
        while True:
            _, _, kind, mid = await self.queue.get()
            while db.editor_busy():                    # an Editor job has the machine; recording/detection go on
                await asyncio.sleep(15)
            try:
                if kind == "process":
                    with costs.ref("moment", mid):
                        await self._process(mid)
                else:
                    await self._render(mid, auto_edit=(kind == "improve"))
            except Exception as e:
                log(f"moment #{mid} failed: {e}", "error")
                self.set_status(mid, "failed", error=str(e)[-1000:])
            finally:
                self.queue.task_done()

    # ------------------------------------------------------------------
    async def _process(self, mid):
        m = db.moment(mid)
        cfg = db.settings()
        if m["status"] == "detected" and m["trigger"] != "manual" and time.time() - m["end_ts"] - db.paused_since(m["end_ts"]) > float(per_source(cfg, "max_queue_wait_min", m["channel"])) * 60:
            self.set_status(mid, "dismissed", error=f"stale: waited over {per_source(cfg, 'max_queue_wait_min', m['channel'])} min in the queue")
            return
        wait = m["end_ts"] + 10 - time.time()          # let the recorder flush the last segment
        if wait > 0 and m["status"] == "detected":
            await asyncio.sleep(wait)

        work = CLIPS_DIR / str(mid)
        if not (m.get("clip_path") and (work / "raw.mp4").exists()):
            self.set_status(mid, "extracting")
            raw, clip_start = await asyncio.to_thread(extract, m["channel"], m["start_ts"], m["end_ts"], work)
            sig = m.get("signals") or {}
            sig["clip_start_ts"] = clip_start
            self.set_status(mid, "transcribing", clip_path=str(raw), signals=sig)
            m = db.moment(mid)
        raw = work / "raw.mp4"
        clip_start = (m.get("signals") or {}).get("clip_start_ts", m["start_ts"])
        info = await asyncio.to_thread(probe, raw)

        if not m.get("transcript"):
            self.set_status(mid, "transcribing")
            async with self.gpu:
                tx = await asyncio.to_thread(transcribe, raw, cfg,
                                             speech_language(m["channel"], cfg))
            if tx.get("language") == "hi" or any(DEVANAGARI.search(w["w"]) for w in tx.get("words", [])[:200]):
                tx = await asyncio.to_thread(hinglish, tx, cfg,     # Hindi captions as clean Hinglish
                                             f"Streamer: {m['channel'].removeprefix('yt-')}. Game: {m.get('game') or 'GTA 6'}.")
            db.update_moment(mid, transcript=tx)
            m = db.moment(mid)
        tx = await self._clip_clock(mid, m, raw)
        langs = cfg.get("auto_languages") or []
        if langs and tx.get("language") and tx["language"] not in langs and len(tx.get("words", [])) > 15:
            # audience is English/Hindi only: never edit or post other-language streams
            self.set_status(mid, "rejected", error=f"stream language {tx['language']} not in {langs}")
            log(f"#{mid} {m['channel']}: rejected, speech is {tx['language']}")
            return

        det = self.mgr.detectors.get(m["channel"])
        chat = det.chat_between(clip_start - 2, clip_start + info["duration"] + 10) if det else []
        if not m.get("timeline"):
            tl = await asyncio.to_thread(timeline, raw, tx.get("words", []), chat, clip_start)
            db.update_moment(mid, timeline=tl)
            m = db.moment(mid)

        if not m.get("judge"):
            self.set_status(mid, "judging")
            dur = info["duration"]
            peak = max(0.5, min(dur - 0.5, m["peak_ts"] - clip_start))
            frames = []
            ts = [dur * f for f in (0.08, 0.3, 0.55)] + [peak - 20, peak - 8, peak, peak + 5, peak + 12]
            for t in sorted({round(min(max(0.3, x), dur - 0.5), 1) for x in ts}):
                p = work / f"f{int(t * 10)}.jpg"
                await asyncio.to_thread(frame, raw, t, p, 640)
                frames.append((t, p))
            try:
                async with self.ai:
                    v = await asyncio.to_thread(judge, m, tx, chat, frames, clip_start, dur, cfg,
                                                timeline_text(m.get("timeline") or []))
            except Exception as e:
                log(f"#{mid} AI judge failed ({str(e)[:200]}); sending to review with a basic edit", "warn")
                v = fallback_verdict(m, peak, dur, str(e)[:120])
            db.update_moment(mid, judge=v, title=v["title"], description=v["description"],
                             hashtags=" ".join(v["hashtags"]))
            m = db.moment(mid)
            log(f"#{mid} {m['channel']}: judge {'KEEP' if v['keep'] else 'drop'} "
                f"{v['category']} {v['confidence']:.2f} - {v['title']}")
        v = m["judge"]
        if m["trigger"] != "manual" and v.get("ai", True) and (not v["keep"] or v["confidence"] < float(per_source(cfg, "judge_min_confidence", m["channel"]))):
            self.set_status(mid, "rejected", error=f"judge: {'drop' if not v['keep'] else 'confidence ' + format(v['confidence'], '.2f')} - {v.get('reason') or ''}"[:400])
            return
        if m["trigger"] != "manual" and v.get("ai", True):
            # the posting queue is already full of finished clips: rendering + critiquing an average clip now only
            # feeds the "queue full" pruner (199 clips went that way, each fully rendered and critiqued first).
            # Only a strong judge verdict is worth the spend until the queue drains.
            from .publisher import pool
            waiting = sum(1 for r in await asyncio.to_thread(pool, None, cfg) if r["status"] == "approved")
            if waiting >= int(cfg.get("queue_max", 30)) and \
                    v["confidence"] < float(cfg.get("queue_full_min_confidence", 0.9)):
                self.set_status(mid, "dismissed", error=f"queue full ({waiting} clips waiting): not rendered")
                return
        await self._render(mid)

    async def _render(self, mid, auto_edit=True):
        """Render, then (if enabled) loop: critic scores the short -> editor revises -> re-render.
        Keeps the best-scoring version. A manual re-render from the panel gets scored but not auto-edited."""
        m = db.moment(mid)
        cfg = db.settings()
        raw = CLIPS_DIR / str(mid) / "raw.mp4"
        plan = {**(m.get("judge") or {}), **(m.get("edits") or {})}
        layout, facecam = await self._layout_for(m["channel"], raw)
        if (m.get("edits") or {}).get("layout"):
            layout = m["edits"]["layout"]
        tx = await self._clip_clock(mid, m, raw) or {}
        words = tx.get("words", [])
        use_critic = bool(cfg["critic_enabled"]) and plan.get("ai", True)
        rounds = int(per_source(cfg, "critic_rounds", m["channel"])) if (use_critic and auto_edit) else 0
        raw_dur = (await asyncio.to_thread(probe, raw))["duration"]
        best, history = None, []

        tl = m.get("timeline") or []
        holes = await asyncio.to_thread(audio_holes, raw)
        for rnd in range(rounds + 1):
            self.set_status(mid, "rendering")
            plan["cuts"] = dead_air(tl, words, float(plan["start"]), float(plan["end"]),
                                    float(cfg["dead_air_min_sec"])) if cfg["dead_air_cut"] else []
            plan["cuts"] += holes                       # audio dropouts in the recording itself
            out = RENDERS_DIR / str(mid) / f"short_r{rnd}.mp4"
            args = (raw, plan, words, m["channel"], layout, facecam, cfg, out)
            if await asyncio.to_thread(offload.has_room):   # a free worker slot renders it; when full, this server helps
                path, thumb, used = await asyncio.to_thread(offload.run, "render_short", args, {}, [raw], [out],
                                                            lambda: render(*args))
            else:
                async with self.enc:
                    path, thumb, used = await asyncio.to_thread(render, *args)
            plan["_layout"] = used
            cand = {"report": None, "path": path, "thumb": thumb, "plan": dict(plan)}
            if not use_critic:
                best = cand
                break
            self.set_status(mid, "critiquing")
            try:
                frames = await asyncio.to_thread(self._short_frames, path, plan)
                async with self.ai:
                    rep = weighted_score(await asyncio.to_thread(critic, path, plan, words, frames, cfg), cfg, m["channel"])
            except Exception as e:
                log(f"#{mid} critic failed: {str(e)[:200]}", "warn")
                best = best or cand
                break
            cand["report"] = rep
            history.append({"round": rnd, "score": rep["virality_score"], "band": rep["band"],
                            "changes": plan.get("_changes", [])})
            log(f"#{mid} critic round {rnd}: {rep['virality_score']} (AI said {rep.get('ai_score')}, {rep['band']}) - {rep['summary'][:120]}")
            if best is None or best["report"] is None or rep["virality_score"] > best["report"]["virality_score"]:
                best = cand
            if rnd == rounds or not rep["worth_another_edit"] or rep["virality_score"] >= int(per_source(cfg, "critic_target", m["channel"])):
                break
            self.set_status(mid, "editing")
            try:
                async with self.ai:
                    rev = await asyncio.to_thread(editor, plan, rep, tx, raw_dur, cfg, timeline_text(tl))
            except Exception as e:
                log(f"#{mid} editor failed: {str(e)[:200]}", "warn")
                break
            plan["_changes"] = rev.pop("changes")
            new_layout = rev.pop("layout")
            plan.update(rev)
            if new_layout != "keep":
                layout = new_layout
            log(f"#{mid} editor: {'; '.join(plan['_changes'])[:200]}")

        p = best["plan"]
        rep = best["report"]
        edits = {k: p.get(k) for k in ("start", "end", "segments", "style", "hook", "context", "zoom_at", "sfx")
                 if p.get(k) is not None}
        edits["layout"] = p.get("_layout")
        fields = dict(render_path=str(best["path"]), thumb_path=str(best["thumb"]), error=None, edits=edits,
                      title=p.get("title"), description=p.get("description"))
        if rep:
            rep["history"] = history
            fields["virality"] = rep
        status = "review"
        if rep and m["trigger"] != "manual" and auto_edit and rep["virality_score"] < int(per_source(cfg, "critic_reject_below", m["channel"])):
            status = "rejected"
            fields["error"] = f"critic: predicted flop ({rep['virality_score']}) - {rep['summary'][:200]}"
        elif cfg["auto_approve"] and plan.get("ai", True):
            # autopilot: a clip either clears the bar and posts, or is dropped. Nothing waits for approval.
            bar = int(per_source(cfg, "auto_approve_min_virality", m["channel"]))
            ok = rep["virality_score"] >= bar if rep else \
                float(plan.get("confidence", 0)) >= float(cfg["auto_approve_min_confidence"])
            status = "approved" if ok else "rejected"
            if not ok:
                fields["error"] = (f"below autopilot bar ({rep['virality_score'] if rep else 'n/a'} < "
                                   f"{bar})" + (f" - {rep['summary'][:200]}" if rep else ""))
        self.set_status(mid, status, **fields)
        log(f"#{mid} done ({p.get('_layout')}) virality {rep['virality_score'] if rep else '-'} -> {status}")

    async def _clip_clock(self, mid, m, raw):
        """Transcripts made before the clock fix are in decoded-audio time (captions drift early by up to
        ~1 s); move them onto the clip's clock once and save."""
        tx = m.get("transcript")
        if tx and tx.get("clock") != "clip" and raw.exists():
            tx = await asyncio.to_thread(to_clip_clock, tx, raw)
            db.update_moment(mid, transcript=tx)
        return tx

    @staticmethod
    def _short_frames(path, plan):
        dur = probe(path)["duration"]
        ts = [0.3, 1.3, 2.6] + [dur * f for f in (0.35, 0.55, 0.75)] + [dur - 0.4]
        ts += [z - float(plan["start"]) + 0.4 for z in plan.get("zoom_at", [])[:1]]
        ts = sorted({round(min(max(0.1, t), dur - 0.2), 1) for t in ts})
        out = []
        for t in ts:
            p = Path(path).with_name(f"c_{int(t * 10)}.jpg")
            frame(path, t, p, 360)
            out.append((t, p))
        return out

    async def _layout_for(self, login, raw):
        ch = db.find_one("channels", {"login": login}) or {}
        fc = db.jl(ch.get("facecam"))
        layout = ch.get("layout") or "auto"
        if layout == "auto":
            # detect on every clip: streamers switch scenes (gameplay with cam overlay <-> full-screen cam)
            box, hint = await asyncio.to_thread(detect_facecam, raw)
            fc = box or {"hint": hint}
            db.update("channels", {"login": login}, facecam=fc)
            log(f"[{login}] layout auto-detect: {hint} {box or ''}")
        if fc and "hint" in fc:
            return (fc["hint"] if layout == "auto" else layout), (fc if "cx" in fc else None)
        return layout, fc
