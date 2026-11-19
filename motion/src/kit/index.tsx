// Scene kit for AI-written scenes (Editor "generated" shots). Scenes import ONLY from "remotion", "react",
// "@remotion/three", "three" and this kit. Everything here is deterministic (frame-driven), so renders are
// repeatable. KIT_DOC in autosocial/scenes.py documents this API for the model: keep the two in sync.
import React from "react";
import { AbsoluteFill, Img, interpolate, random, spring, staticFile, useCurrentFrame, useVideoConfig, Easing } from "remotion";

export { Easing };

// ------------------------------------------------------------------ time helpers
/** current time in seconds */
export const useT = () => {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  return f / fps;
};
/** 0..1 between seconds a and b, eased */
export const prog = (t: number, a: number, b: number, ease = Easing.inOut(Easing.cubic)) =>
  interpolate(t, [a, b], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: ease });
/** springy 0..1 that starts at second `at` */
export const usePop = (at = 0, damping = 12) => {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  return spring({ frame: f - at * fps, fps, config: { damping, mass: 0.6 } });
};
/** keyframes: [[t, value], ...] -> value at time t (linear between, eased) */
export const kf = (t: number, keys: [number, number][]) => {
  const ks = [...keys].sort((a, b) => a[0] - b[0]);
  for (let i = 1; i < ks.length; i++) if (ks[i][0] <= ks[i - 1][0]) ks[i] = [ks[i - 1][0] + 0.001, ks[i][1]];
  return ks.length === 1 ? ks[0][1] : interpolate(t, ks.map(k => k[0]), ks.map(k => k[1]),
    { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.inOut(Easing.quad) });
};

// ------------------------------------------------------------------ backgrounds and layout
export const Bg: React.FC<{ from?: string; to?: string; angle?: number; children?: React.ReactNode }> =
  ({ from = "#0f172a", to = "#1e293b", angle = 180, children }) => (
    <AbsoluteFill style={{ background: `linear-gradient(${angle}deg, ${from}, ${to})` }}>{children}</AbsoluteFill>
  );

/** gentle camera: slow zoom and drift over the whole scene */
export const Camera: React.FC<{ zoom?: [number, number]; x?: [number, number]; y?: [number, number]; children?: React.ReactNode }> =
  ({ zoom = [1, 1.08], x = [0, 0], y = [0, 0], children }) => {
    const f = useCurrentFrame();
    const { durationInFrames } = useVideoConfig();
    const p = f / Math.max(1, durationInFrames - 1);
    const z = zoom[0] + (zoom[1] - zoom[0]) * p;
    return <AbsoluteFill style={{ transform: `translate(${x[0] + (x[1] - x[0]) * p}px, ${y[0] + (y[1] - y[0]) * p}px) scale(${z})` }}>{children}</AbsoluteFill>;
  };

/** screen shake between seconds a and b */
export const Shake: React.FC<{ a: number; b: number; amp?: number; children?: React.ReactNode }> = ({ a, b, amp = 14, children }) => {
  const f = useCurrentFrame();
  const t = useT();
  const on = t >= a && t <= b ? 1 - (t - a) / Math.max(0.01, b - a) : 0;
  const dx = (random(`sx${f}`) - 0.5) * 2 * amp * on, dy = (random(`sy${f}`) - 0.5) * 2 * amp * on;
  return <AbsoluteFill style={{ transform: `translate(${dx}px, ${dy}px)` }}>{children}</AbsoluteFill>;
};

/** white flash at second `at` */
export const Flash: React.FC<{ at: number; color?: string }> = ({ at, color = "#fff" }) => {
  const t = useT();
  const o = interpolate(t, [at, at + 0.06, at + 0.4], [0, 0.9, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return <AbsoluteFill style={{ background: color, opacity: o }} />;
};

export const Vignette: React.FC<{ strength?: number }> = ({ strength = 0.55 }) => (
  <AbsoluteFill style={{ background: `radial-gradient(ellipse at center, transparent 45%, rgba(0,0,0,${strength}) 100%)` }} />
);

/** film look: grain + letterbox bars (cinematic) */
export const Film: React.FC<{ bars?: boolean; grain?: number }> = ({ bars = true, grain = 0.08 }) => {
  const f = useCurrentFrame();
  const { width, height } = useVideoConfig();
  const bh = bars ? Math.round(height * 0.1) : 0;
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      <svg width={width} height={height} style={{ position: "absolute", opacity: grain }}>
        <filter id={`g${f % 6}`}><feTurbulence baseFrequency="0.9" numOctaves={2} seed={f % 6} /></filter>
        <rect width="100%" height="100%" filter={`url(#g${f % 6})`} />
      </svg>
      {bh > 0 && <><div style={{ position: "absolute", top: 0, left: 0, right: 0, height: bh, background: "#000" }} />
        <div style={{ position: "absolute", bottom: 0, left: 0, right: 0, height: bh, background: "#000" }} /></>}
    </AbsoluteFill>
  );
};

// ------------------------------------------------------------------ text
/** big kinetic title: words pop in one by one starting at `at` */
export const Title: React.FC<{ text: string; sub?: string; at?: number; color?: string; accent?: string; size?: number; y?: string; font?: string }> =
  ({ text, sub, at = 0.1, color = "#fff", accent = "#facc15", size, y = "50%", font = "Montserrat, Inter, system-ui, sans-serif" }) => {
    const { width } = useVideoConfig();
    const s = size ?? Math.round(width * 0.075);
    const words = text.split(/\s+/);
    const f = useCurrentFrame();
    const { fps } = useVideoConfig();
    return (
      <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", top: `calc(${y} - 50%)` }}>
        <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "center", gap: s * 0.25, maxWidth: width * 0.86, textAlign: "center" }}>
          {words.map((w, i) => {
            const p = spring({ frame: f - (at + i * 0.09) * fps, fps, config: { damping: 11, mass: 0.5 } });
            return <span key={i} style={{ fontFamily: font, fontWeight: 900, fontSize: s, lineHeight: 1.05, color: i === words.length - 1 ? accent : color,
              transform: `translateY(${(1 - p) * s * 0.6}px) scale(${0.6 + 0.4 * p})`, opacity: p, textShadow: "0 6px 24px rgba(0,0,0,.45)", display: "inline-block" }}>{w}</span>;
          })}
        </div>
        {sub && <div style={{ fontFamily: font, fontWeight: 600, fontSize: s * 0.36, color, opacity: prog(useT(), at + 0.5, at + 1), marginTop: s * 0.3 }}>{sub}</div>}
      </AbsoluteFill>
    );
  };

/** karaoke caption: the narration, a few words at a time, current word highlighted. Pass the narration
 *  text and the seconds it is spoken (start/end); words are spread evenly over that time. */
export const Caption: React.FC<{ text: string; start?: number; end?: number; color?: string; accent?: string; y?: string; per?: number;
  variant?: "karaoke" | "subtitle" }> =
  ({ text, start = 0, end, color = "#fff", accent = "#facc15", y = "82%", per = 4, variant = "karaoke" }) => {
    const t = useT();
    const { width, durationInFrames, fps } = useVideoConfig();
    const e = end ?? durationInFrames / fps - 0.2;
    const words = text.split(/\s+/).filter(Boolean);
    if (!words.length || t < start || t > e + 0.3) return null;
    if (variant === "subtitle") {
      // film subtitles: small, white, sentence case, one line at a time, soft fade
      const lines: string[] = [];
      words.forEach(w => { const l = lines[lines.length - 1]; if (!l || (l + " " + w).length > 42) lines.push(w); else lines[lines.length - 1] = l + " " + w; });
      const li = Math.min(lines.length - 1, Math.floor(((t - start) / Math.max(0.1, e - start)) * lines.length));
      const ls = start + (e - start) * li / lines.length, le = start + (e - start) * (li + 1) / lines.length;
      const o = interpolate(t, [ls, ls + 0.2, le, le + 0.25], [0, 1, 1, li === lines.length - 1 ? 0 : 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
      return (
        <AbsoluteFill style={{ alignItems: "center", justifyContent: "flex-end", paddingBottom: Math.round(width < 1300 ? width * 0.3 : width * 0.045) }}>
          <div style={{ opacity: o, maxWidth: width * 0.8, textAlign: "center", fontFamily: "Inter, system-ui, sans-serif", fontWeight: 500,
            fontSize: Math.round(width * (width < 1300 ? 0.042 : 0.022)), color, textShadow: "0 2px 6px rgba(0,0,0,.85), 0 0 2px rgba(0,0,0,.9)", letterSpacing: "0.01em" }}>
            {lines[li]}
          </div>
        </AbsoluteFill>
      );
    }
    const i = Math.min(words.length - 1, Math.floor(((t - start) / Math.max(0.1, e - start)) * words.length));
    const g = Math.floor(i / per) * per;
    const s = Math.round(width * (width < 1300 ? 0.062 : 0.04));
    return (
      <AbsoluteFill style={{ alignItems: "center", top: `calc(${y} - 50%)`, justifyContent: "center" }}>
        <div style={{ maxWidth: width * 0.84, textAlign: "center", fontFamily: "Montserrat, Inter, system-ui, sans-serif", fontWeight: 900,
          fontSize: s, lineHeight: 1.15, color, WebkitTextStroke: `${Math.round(s / 14)}px #000`, paintOrder: "stroke fill",
          textShadow: "0 4px 18px rgba(0,0,0,.6)", textTransform: "uppercase" }}>
          {words.slice(g, g + per).map((w, k) => <span key={k} style={{ color: g + k === i ? accent : color }}>{w} </span>)}
        </div>
      </AbsoluteFill>
    );
  };

/** speech bubble near a point (px) */
export const Bubble: React.FC<{ text: string; x: number; y: number; at?: number; width?: number; dark?: boolean }> =
  ({ text, x, y, at = 0, width = 420, dark = false }) => {
    const p = usePop(at);
    return (
      <div style={{ position: "absolute", left: x - width / 2, top: y, width, transform: `translateY(-100%) scale(${p})`, transformOrigin: "50% 100%",
        background: dark ? "#111" : "#fff", color: dark ? "#fff" : "#111", borderRadius: 26, padding: "18px 24px", border: "4px solid #111",
        fontFamily: "Comic Sans MS, Inter, system-ui, sans-serif", fontWeight: 700, fontSize: 34, lineHeight: 1.2, textAlign: "center" }}>
        {text}
        <div style={{ position: "absolute", left: width / 2 - 14, bottom: -22, width: 0, height: 0, borderLeft: "14px solid transparent",
          borderRight: "14px solid transparent", borderTop: `22px solid #111` }} />
      </div>
    );
  };

/** animated bar chart (infographics) */
export const Bars: React.FC<{ data: { label: string; value: number; color?: string }[]; at?: number; max?: number; unit?: string }> =
  ({ data, at = 0.2, max, unit = "" }) => {
    const t = useT();
    const { width, height } = useVideoConfig();
    const m = max ?? Math.max(...data.map(d => d.value), 1);
    const bw = (width * 0.7) / data.length;
    return (
      <AbsoluteFill style={{ alignItems: "flex-end", justifyContent: "center", flexDirection: "row", gap: bw * 0.2, paddingBottom: height * 0.18 }}>
        {data.map((d, i) => {
          const p = prog(t, at + i * 0.15, at + i * 0.15 + 0.9, Easing.out(Easing.cubic));
          return (
            <div key={i} style={{ width: bw * 0.8, display: "flex", flexDirection: "column", alignItems: "center", fontFamily: "Inter, system-ui", color: "#fff" }}>
              <div style={{ fontWeight: 800, fontSize: bw * 0.18, marginBottom: 8 }}>{Math.round(d.value * p)}{unit}</div>
              <div style={{ width: "100%", height: (height * 0.5) * (d.value / m) * p, background: d.color ?? "#38bdf8", borderRadius: 10 }} />
              <div style={{ fontWeight: 600, fontSize: bw * 0.13, marginTop: 10, textAlign: "center" }}>{d.label}</div>
            </div>
          );
        })}
      </AbsoluteFill>
    );
  };

// ------------------------------------------------------------------ images (AI-generated stills)
/** a still with a slow camera move (Ken Burns). src = file name of a generated image. */
export const Still: React.FC<{ src: string; from?: { s: number; x: number; y: number }; to?: { s: number; x: number; y: number }; fit?: "cover" | "contain" }> =
  ({ src, from = { s: 1.05, x: 0, y: 0 }, to = { s: 1.18, x: -30, y: -10 }, fit = "cover" }) => {
    const f = useCurrentFrame();
    const { durationInFrames } = useVideoConfig();
    const p = Easing.inOut(Easing.quad)(f / Math.max(1, durationInFrames - 1));
    const s = from.s + (to.s - from.s) * p, x = from.x + (to.x - from.x) * p, y = from.y + (to.y - from.y) * p;
    return <AbsoluteFill style={{ overflow: "hidden", background: "#000" }}>
      <Img src={staticFile(src)} style={{ width: "100%", height: "100%", objectFit: fit, transform: `translate(${x}px, ${y}px) scale(${s})` }} />
    </AbsoluteFill>;
  };

// ------------------------------------------------------------------ particles
export const Particles: React.FC<{ kind?: "rain" | "snow" | "sparks" | "dust" | "confetti"; count?: number; color?: string }> =
  ({ kind = "dust", count = 80, color }) => {
    const t = useT();
    const { width, height } = useVideoConfig();
    const items = Array.from({ length: count }, (_, i) => {
      const r1 = random(`p${i}a`), r2 = random(`p${i}b`), r3 = random(`p${i}c`);
      if (kind === "rain") {
        const y = ((r2 * height + t * (1400 + r3 * 600)) % (height + 80)) - 40;
        return <div key={i} style={{ position: "absolute", left: r1 * width, top: y, width: 2, height: 34, background: color ?? "rgba(180,200,255,.55)", transform: "rotate(12deg)" }} />;
      }
      if (kind === "snow") {
        const y = ((r2 * height + t * (60 + r3 * 90)) % (height + 20)) - 10;
        const x = r1 * width + Math.sin(t * 1.5 + i) * 20;
        return <div key={i} style={{ position: "absolute", left: x, top: y, width: 4 + r3 * 6, height: 4 + r3 * 6, borderRadius: "50%", background: color ?? "#fff", opacity: 0.85 }} />;
      }
      if (kind === "confetti") {
        const y = ((r2 * height * 0.3 + t * (300 + r3 * 300)) % (height + 40)) - 20;
        const hues = ["#f43f5e", "#facc15", "#22c55e", "#38bdf8", "#a855f7"];
        return <div key={i} style={{ position: "absolute", left: r1 * width + Math.sin(t * 3 + i) * 30, top: y, width: 14, height: 8, background: hues[i % 5], transform: `rotate(${t * 300 + i * 40}deg)` }} />;
      }
      const sp = kind === "sparks";
      const y = height - ((r2 * height + t * (sp ? 260 : 25) * (0.5 + r3)) % height);
      return <div key={i} style={{ position: "absolute", left: r1 * width + Math.sin(t + i) * 15, top: y, width: sp ? 4 : 3, height: sp ? 4 : 3, borderRadius: "50%",
        background: color ?? (sp ? "#fbbf24" : "rgba(255,255,255,.5)"), boxShadow: sp ? "0 0 8px #f59e0b" : undefined, opacity: 0.4 + r3 * 0.6 }} />;
    });
    return <AbsoluteFill style={{ pointerEvents: "none" }}>{items}</AbsoluteFill>;
  };

// ------------------------------------------------------------------ stickman (2D, SVG)
export type Pose = "stand" | "walk" | "run" | "wave" | "point" | "jump" | "sit" | "cheer" | "think" | "fall" | "shrug" | "fight";
type Angles = { la1: number; la2: number; ra1: number; ra2: number; ll1: number; ll2: number; rl1: number; rl2: number; lean: number; lift: number };
// angles in degrees from straight down (arms: shoulder, elbow; legs: hip, knee); lift = body up (px at scale 1)
const POSES: Record<Exclude<Pose, "walk" | "run">, Angles> = {
  stand: { la1: 12, la2: 6, ra1: -12, ra2: -6, ll1: 6, ll2: 0, rl1: -6, rl2: 0, lean: 0, lift: 0 },
  wave: { la1: 12, la2: 6, ra1: -150, ra2: -30, ll1: 6, ll2: 0, rl1: -6, rl2: 0, lean: 0, lift: 0 },
  point: { la1: 12, la2: 6, ra1: -90, ra2: 0, ll1: 6, ll2: 0, rl1: -6, rl2: 0, lean: -4, lift: 0 },
  jump: { la1: 150, la2: 20, ra1: -150, ra2: -20, ll1: 30, ll2: -50, rl1: -30, rl2: 50, lean: 0, lift: 70 },
  sit: { la1: 30, la2: 30, ra1: -30, ra2: -30, ll1: 90, ll2: -90, rl1: 80, rl2: -90, lean: 0, lift: -55 },
  cheer: { la1: 160, la2: 10, ra1: -160, ra2: -10, ll1: 10, ll2: 0, rl1: -10, rl2: 0, lean: 0, lift: 10 },
  think: { la1: 15, la2: 6, ra1: -40, ra2: -140, ll1: 6, ll2: 0, rl1: -6, rl2: 0, lean: 3, lift: 0 },
  fall: { la1: 120, la2: 40, ra1: -100, ra2: -20, ll1: 50, ll2: 20, rl1: -20, rl2: 30, lean: 70, lift: -60 },
  shrug: { la1: 60, la2: 100, ra1: -60, ra2: -100, ll1: 6, ll2: 0, rl1: -6, rl2: 0, lean: 0, lift: 0 },
  fight: { la1: -60, la2: -100, ra1: -80, ra2: -110, ll1: 25, ll2: -10, rl1: -20, rl2: 10, lean: -8, lift: -10 },
};
const cyc = (t: number, speed: number, run: boolean): Angles => {
  const s = Math.sin(t * speed), c = Math.cos(t * speed);
  const a = run ? 55 : 30, l = run ? 45 : 28;
  return { la1: -a * s, la2: run ? -70 : -15, ra1: a * s, ra2: run ? -70 : -15, ll1: l * s, ll2: Math.max(0, -c) * (run ? 70 : 35),
    rl1: -l * s, rl2: Math.max(0, c) * (run ? 70 : 35), lean: run ? -12 : -3, lift: Math.abs(c) * (run ? 10 : 4) };
};
const anglesFor = (pose: Pose, t: number): Angles =>
  pose === "walk" ? cyc(t, 9, false) : pose === "run" ? cyc(t, 15, true) :
  pose === "wave" ? { ...POSES.wave, ra2: -30 + Math.sin(t * 10) * 35 } : POSES[pose];
const mix = (a: Angles, b: Angles, k: number): Angles =>
  Object.fromEntries(Object.keys(a).map(n => [n, (a as any)[n] * (1 - k) + (b as any)[n] * k])) as Angles;

/** where a character is and how it stands at the current time, from its beats (shared by Stickman and Kid) */
export const useBeats = (beats: Beat[]) => {
  const t = useT();
  const bs = [...beats].sort((a, b) => a.t - b.t);
  let i = 0;
  while (i < bs.length - 1 && bs[i + 1].t <= t) i++;
  const A = bs[i], B = bs[Math.min(i + 1, bs.length - 1)];
  const k = B.t > A.t ? Math.min(1, Math.max(0, (t - A.t) / Math.min(0.35, B.t - A.t))) : 0;
  const moving = B.t > A.t ? Math.min(1, Math.max(0, (t - A.t) / (B.t - A.t))) : 0;
  const x = A.x + (B.x - A.x) * Easing.inOut(Easing.quad)(moving), y = A.y + (B.y - A.y) * moving;
  const travelling = Math.abs(B.x - A.x) > 5 && t < B.t && (A.pose === "walk" || A.pose === "run");
  const ang = travelling ? anglesFor(A.pose, t) : mix(anglesFor(A.pose, t), anglesFor(B.pose, t), A.pose === B.pose ? 0 : k);
  const face = (travelling ? Math.sign(B.x - A.x) || 1 : (B.face ?? A.face ?? 1)) as number;
  const mood = (k > 0.5 ? B.mood : A.mood) ?? "neutral";
  return { x, y, ang, face, mood, pose: k > 0.5 ? B.pose : A.pose };
};

/** one keyframe of a stickman's acting: at second t he is at (x, y) (feet, px) in `pose`, facing dir */
export type Beat = { t: number; x: number; y: number; pose: Pose; face?: 1 | -1; mood?: "happy" | "sad" | "angry" | "shock" | "neutral" };

/** a stick figure that acts out `beats` (moves and blends poses between them). scale 1 = about 300 px tall. */
export const Stickman: React.FC<{ beats: Beat[]; scale?: number; color?: string; width?: number; head?: string; accessory?: "none" | "cap" | "tie" | "cape" | "glasses"; talkFrom?: number; talkTo?: number }> =
  ({ beats, scale = 1, color = "#111", width = 9, head, accessory = "none", talkFrom = -1, talkTo = -1 }) => {
    const t = useT();
    const { x, y, ang, face, mood } = useBeats(beats);
    const r = (d: number) => (d * Math.PI) / 180;
    const seg = (x0: number, y0: number, a1: number, a2: number, L: number) => {
      const x1 = x0 + Math.sin(r(a1)) * L, y1 = y0 + Math.cos(r(a1)) * L;
      const x2 = x1 + Math.sin(r(a1 + a2)) * L, y2 = y1 + Math.cos(r(a1 + a2)) * L;
      return `M${x0},${y0} L${x1},${y1} L${x2},${y2}`;
    };
    const hipY = -110 - ang.lift, neckY = hipY - 95, headR = 34;
    const talking = t >= talkFrom && t <= talkTo;
    const mouthOpen = talking ? (Math.sin(t * 22) + 1) * 5 : 0;
    const mouth = mood === "happy" ? "M-12,10 Q0,22 12,10" : mood === "sad" ? "M-12,18 Q0,6 12,18" : mood === "shock" ? "" : "M-10,14 L10,14";
    return (
      <svg style={{ position: "absolute", left: x - 200 * scale, top: y - 400 * scale, overflow: "visible" }} width={400 * scale} height={400 * scale} viewBox="-200 -400 400 400">
        <g transform={`scale(${face},1) rotate(${ang.lean}, 0, ${hipY})`} stroke={color} strokeWidth={width} strokeLinecap="round" strokeLinejoin="round" fill="none">
          {accessory === "cape" && <path d={`M-8,${neckY + 8} Q-60,${hipY - 20} -45,${hipY + 30} L5,${hipY}`} fill="#dc2626" stroke="none" />}
          <path d={seg(0, hipY, ang.ll1, ang.ll2, 55)} />
          <path d={seg(0, hipY, ang.rl1, ang.rl2, 55)} />
          <path d={`M0,${hipY} L0,${neckY}`} />
          <path d={seg(0, neckY + 10, ang.la1, ang.la2, 48)} />
          <path d={seg(0, neckY + 10, ang.ra1, ang.ra2, 48)} />
          {accessory === "tie" && <path d={`M0,${neckY + 4} L-7,${neckY + 40} L0,${neckY + 50} L7,${neckY + 40} Z`} fill="#dc2626" stroke="none" />}
          <g transform={`translate(0, ${neckY - headR})`}>
            <circle r={headR} fill={head ?? "#fff"} />
            {/* face looks forward (+x) */}
            {mood === "angry" && <><path d="M2,-14 L16,-8" strokeWidth={4} /><path d="M26,-8 L34,-14" strokeWidth={4} /></>}
            <circle cx={12} cy={-4} r={3.5} fill={color} stroke="none" /><circle cx={26} cy={-4} r={3.5} fill={color} stroke="none" />
            <g transform="translate(18,0)" strokeWidth={4}>
              {mood === "shock" || talking ? <ellipse cx={0} cy={14} rx={6} ry={3 + mouthOpen + (mood === "shock" ? 6 : 0)} fill={color} stroke="none" /> : <path d={mouth} />}
            </g>
            {accessory === "cap" && <path d={`M-${headR},-8 Q0,-${headR + 22} ${headR},-8 L${headR + 22},-6`} fill="#2563eb" stroke={color} strokeWidth={5} />}
            {accessory === "glasses" && <g strokeWidth={4}><circle cx={12} cy={-4} r={9} /><circle cx={30} cy={-4} r={9} /><path d="M21,-4 L21,-4" /></g>}
          </g>
        </g>
      </svg>
    );
  };

/** simple ground line / floor for stickman scenes */
export const Ground: React.FC<{ y: number; color?: string; width?: number }> = ({ y, color = "#111", width = 8 }) => (
  <div style={{ position: "absolute", left: 0, right: 0, top: y, height: width, background: color, borderRadius: width }} />
);

// 3D voxel worlds (Minecraft-like / Roblox-like): see voxel.tsx
export * from "./voxel";
export * from "./roblox";
export * from "./fx";
export * from "./toon";
export * from "./info";

// ------------------------------------------------------------------ fallback scene (used when a scene's code fails)
export const Card: React.FC<{ title: string; text?: string; bg?: [string, string] }> = ({ title, text, bg = ["#0f172a", "#312e81"] }) => (
  <Bg from={bg[0]} to={bg[1]}>
    <Camera><Particles kind="dust" count={50} /><Title text={title} sub={text} /></Camera>
    <Vignette />
  </Bg>
);
