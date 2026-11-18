"""Live moment detection: chat velocity + emote mood + 'clip it' + loudness + Twitch clips.

Every channel is compared against its *own* recent baseline (median/MAD of the last
10 minutes), so a quiet chat of a huge streamer and a hype chat of a small one are
treated fairly.
"""
import re
from .config import per_source
import statistics
import time
from collections import Counter, deque

WORDS = {
    "funny": {"kekw", "lul", "lulw", "lmao", "lmfao", "omegalul", "lol", "lolw", "kekl", "pepelaugh",
              "icant", "xdd", "xd", "haha", "hahaha", "hahahaha", "kek", "dead", "deadge", "😂", "🤣", "💀",
              "kekwait", "omegakek", "aware", "classic", "clueless", "lmaooo", "lmaoo"},
    "epic": {"pog", "pogchamp", "poggers", "pogu", "w", "ww", "www", "insane", "clean", "goated", "holy",
             "sheesh", "🔥", "letsgo", "letsgoo", "peak", "cinema", "goat", "nuts", "clutch", "pogcrazy",
             "ez", "gg", "huge", "hype"},
    "fail": {"l", "ll", "lll", "sadge", "f", "rip", "copium", "bozo", "oof", "unlucky", "noooo", "nooo",
             "classic", "throw", "throwing", "washed", "bruh"},
    "wtf": {"?", "??", "???", "wtf", "monkas", "monkaw", "huh", "nah", "wait", "omg", "what", "hello",
            "dinkdonk", "wha", "bro", "nahh", "ayo", "sus", "weirdchamp"},
}
CLIP_RE = re.compile(r"\bclip(\s?it|ped|\s?that)?\b", re.I)
TOKEN_RE = re.compile(r"[\w']+|[?!]+|[^\w\s]", re.U)

WINDOW = 6          # seconds summed per evaluation
HISTORY = 600       # seconds of baseline
WARMUP = 60         # seconds of data before we allow triggers


def classify(text: str):
    toks = [t.lower() for t in TOKEN_RE.findall(text)]
    hits = set()
    if text.strip() and set(text.strip()) <= {"?", " "}:
        hits.add("wtf")
    for cat, words in WORDS.items():
        if any(t in words for t in toks):
            hits.add(cat)
    return hits, bool(CLIP_RE.search(text))


def robust_z(x, hist, floor):
    if len(hist) < 10:
        return 0.0
    med = statistics.median(hist)
    mad = statistics.median(abs(h - med) for h in hist) * 1.4826
    return (x - med) / max(mad, floor(med))


class ChannelDetector:
    def __init__(self, login):
        self.login = login
        self.bins: dict[int, Counter] = {}
        self.users: dict[int, dict[str, set]] = {}    # second -> category -> chatters
        self.audio: dict[int, float] = {}
        self.chat_lines = deque(maxlen=4000)        # (ts, user, text) for the AI judge
        self.hist_msgs = deque(maxlen=HISTORY)
        self.hist_loud = deque(maxlen=HISTORY)
        self.motion: dict[int, float] = {}          # second -> visual change (keyframe diff)
        self.hist_motion = deque(maxlen=HISTORY)
        self.series = deque(maxlen=300)             # (t, score, msgs/s) for the panel graph
        self.clip_events = deque(maxlen=50)         # timestamps of viewer-made Twitch clips
        self.started = time.time()
        self.first_msg = None
        self.no_chat = False                        # YouTube sources: score on audio + motion only                       # baseline only starts once chat is flowing
        self.armed = None                          # {"t", "score", "parts"}
        self.cooldown_until = 0
        self.last = {}

    # ----- inputs (called from chat / recorder / helix pollers)
    def add_message(self, ts, user, text):
        s = int(ts)
        if self.first_msg is None:
            self.first_msg = time.time()
            self.no_chat = False                    # chat is flowing (YouTube reader works)
        b = self.bins.setdefault(s, Counter())
        b["msgs"] += 1
        # one user spamming can't fake a moment: mood / clip-it count each chatter once per window
        u = self.users.setdefault(s, {})
        u.setdefault("_all", set()).add(user)
        hits, clip = classify(text)
        for h in hits:
            u.setdefault(h, set()).add(user)
        if clip:
            u.setdefault("clipit", set()).add(user)
        self.chat_lines.append((ts, user, text[:200]))

    def add_event(self, ts, kind, tags):
        b = self.bins.setdefault(int(ts), Counter())
        if kind == "bits" and int(tags.get("bits", 0) or 0) >= 500:
            b["bigbits"] += 1
        elif kind in ("raid", "submysterygift"):
            b["hype_event"] += 1

    def add_motion(self, ts, diff):
        s = int(ts)
        self.motion[s] = max(self.motion.get(s, 0.0), diff)
        self.hist_motion.append(diff)

    def add_audio(self, ts, dbfs):
        s = int(ts)
        self.audio[s] = max(self.audio.get(s, -120.0), dbfs)

    def add_twitch_clip(self, created_ts):
        if created_ts not in self.clip_events:
            self.clip_events.append(created_ts)

    # ----- evaluation, once per second
    def tick(self, now, cfg):
        t = int(now) - 1
        win = Counter()
        uniq: dict[str, set] = {}
        for s in range(t - WINDOW + 1, t + 1):
            win.update(self.bins.get(s, {}))
            for k, v in self.users.get(s, {}).items():
                uniq.setdefault(k, set()).update(v)
        # chat signal = unique chatters (spam-proof); mood/clip-it also by unique chatter
        msgs = len(uniq.get("_all", ()))
        for c in list(WORDS) + ["clipit"]:
            win[c] = len(uniq.get(c, ()))
        loud_vals = [self.audio[s] for s in range(t - 2, t + 1) if s in self.audio]
        loud = max(loud_vals) if loud_vals else None

        z_chat = robust_z(msgs, self.hist_msgs, lambda m: max(2.0, m ** 0.5))
        z_loud = robust_z(loud, self.hist_loud, lambda m: 3.0) if loud is not None else 0.0
        mood = {c: (win[c] / msgs if msgs else 0.0) for c in WORDS}
        top_cat = max(mood, key=mood.get) if msgs else "unknown"
        clip_bonus = sum(3.0 for c in self.clip_events if 0 <= now - c <= 45)

        parts = {
            "chat": round(max(0.0, z_chat), 2),
            "mood": round(3.0 * mood.get(top_cat, 0) * min(msgs, 20) / 20, 2),
            "loud": round((2.2 if self.no_chat else 0.6) * max(0.0, z_loud), 2),
            "clipit": round(0.75 * min(win["clipit"], 4), 2),
            "twitch_clips": clip_bonus,
            "events": 1.5 * (win["bigbits"] + win["hype_event"]),
            # big on-screen change (cutscene, explosion, new area) only counts when chat or audio also reacts
            "visual": round(min(2.0, 0.5 * max(0.0, robust_z(max([self.motion.get(s, 0) for s in range(t - 8, t + 1)] or [0]),
                                                             self.hist_motion, lambda m: 4.0)))
                            * (1 if (z_chat > 1 or z_loud > 1) else 0), 2),
        }
        score = round(sum(parts.values()), 2)

        chat_flowing = self.first_msg is not None and now - self.first_msg > WINDOW
        if chat_flowing:
            self.hist_msgs.append(msgs)
        if loud is not None:
            self.hist_loud.append(loud)
        self.series.append((t, score, round(msgs / WINDOW, 1)))
        self.last = {"score": score, "msgs_per_s": round(win["msgs"] / WINDOW, 1), "chatters": msgs, "mood": {k: round(v, 2) for k, v in mood.items()},
                     "top": top_cat, "loud": round(loud, 1) if loud is not None else None, "parts": parts,
                     "warm": self.warm()}

        # prune
        for d in (self.bins, self.audio, self.users, self.motion):
            for k in [k for k in d if k < t - 900]:
                del d[k]

        return self._trigger(now, t, score, parts, cfg)

    def _trigger(self, now, t, score, parts, cfg):
        thr = float(per_source(cfg, "detect_threshold", self.login)) * (0.7 if self.no_chat else 1.0)   # YouTube: audio/visual only
        if self.armed:
            if score > self.armed["score"]:
                self.armed.update(t=t, score=score, parts=parts)
            if t - self.armed["t"] >= 8:
                m = self._make_moment(self.armed, cfg)
                self.armed = None
                self.cooldown_until = now + float(per_source(cfg, "cooldown_sec", self.login))
                return m
            return None
        if score >= thr and now >= self.cooldown_until and self.warm():
            self.armed = {"t": t, "score": score, "parts": parts}
        return None

    def warm(self):
        if self.no_chat:
            return len(self.hist_loud) >= WARMUP
        return len(self.hist_msgs) >= WARMUP and len(self.hist_loud) >= WARMUP // 2

    def _make_moment(self, peak, cfg, trigger="auto"):
        chat_peak = peak["t"]
        video_peak = chat_peak - float(cfg["chat_lag_sec"])
        # if the streamer got loud just before chat exploded, that's the real moment
        cand = [(self.audio[s], s) for s in range(chat_peak - 15, chat_peak + 1) if s in self.audio]
        if cand and len(self.hist_loud) > 30:
            db, s = max(cand)
            if robust_z(db, self.hist_loud, lambda m: 3.0) > 1.5:
                video_peak = s
        mix = Counter()
        for s in range(chat_peak - 10, chat_peak + 6):
            for c in WORDS:
                mix[c] += len(self.users.get(s, {}).get(c, ()))
        cat = mix.most_common(1)[0][0] if sum(mix.values()) else "unknown"
        return {
            "channel": self.login, "peak_ts": video_peak,
            "start_ts": video_peak - float(cfg["pre_sec"]), "end_ts": video_peak + float(cfg["post_sec"]),
            "score": peak["score"], "category_guess": cat, "trigger": trigger,
            "signals": {"parts": peak["parts"], "mood_counts": dict(mix), "chat_peak": chat_peak},
        }

    def manual_moment(self, seconds_back, cfg):
        now = time.time()
        return {
            # the button sets where the moment is; the AI still gets minutes of context before it
            "channel": self.login, "peak_ts": now - min(8, seconds_back / 2),
            "start_ts": now - max(seconds_back, float(cfg["pre_sec"])), "end_ts": now,
            "score": 0, "category_guess": "manual", "trigger": "manual", "signals": {"manual": True},
        }

    def chat_between(self, a, b, limit=250):
        lines = [(ts, u, x) for ts, u, x in self.chat_lines if a <= ts <= b]
        if len(lines) > limit:
            step = len(lines) / limit
            lines = [lines[int(i * step)] for i in range(limit)]
        return lines
